package auth

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/cookiejar"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib"
)

type mock struct{}

func (mock) RoundTrip(r *http.Request) (*http.Response, error) {
	body := ""
	switch r.URL.String() {
	case "https://accounts.feishu.cn/oauth/v3/token":
		if r.Method != "POST" || r.FormValue("client_id") != "cli_test" || r.FormValue("client_secret") != "dummy" || r.FormValue("code_verifier") != "" {
			return nil, ErrProvider
		}
		code := r.FormValue("code")
		scopes := ""
		if r.FormValue("grant_type") == "client_credentials" {
			code = "service"
		} else if r.FormValue("grant_type") != "authorization_code" {
			return nil, ErrProvider
		}
		if strings.HasSuffix(code, "-grant") {
			scopes = "docx:document:readonly"
		}
		body = fmt.Sprintf(`{"code":0,"access_token":%q,"expires_in":60,"scope":%q}`, code, scopes)
		if code == "expired" {
			body = `{"code":20003,"msg":"private details"}`
		}
	case "https://open.feishu.cn/open-apis/authen/v1/user_info":
		who := strings.TrimSuffix(strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "), "-grant")
		tenant := "company"
		if who == "other" {
			tenant = "outside"
		}
		body = fmt.Sprintf(`{"code":0,"data":{"tenant_key":%q,"open_id":%q}}`, tenant, who)
	case "https://open.feishu.cn/open-apis/application/v6/scopes":
		if r.Header.Get("Authorization") != "Bearer service" {
			return nil, ErrProvider
		}
		body = `{"code":0,"data":{"scopes":[{"scope_type":"user","scope_name":"docx:document:readonly","grant_status":1}]}}`
	default:
		return nil, ErrProvider
	}
	return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body)), Header: http.Header{}}, nil
}
func TestInventory(t *testing.T) {
	s := "docx:document:readonly"
	cl := Client{App{"cli_test", "dummy"}, mock{}}
	inv, e := cl.Inventory(t.Context())
	if e != nil || inv.Check("user", s) != "granted" || inv.Check("tenant", s) != "missing" {
		t.Fatal("identity mixup")
	}
	if (Inventory{{s, "user", 2}}).Check("user", s) != "review" || (Inventory(nil)).Check("user", s) != "unknown" {
		t.Fatal("unsafe grant state")
	}
	if _, _, e := cl.Identify(t.Context(), "expired"); e == nil || strings.Contains(e.Error(), "private") {
		t.Fatal("failed token accepted")
	}
}
func TestSession(t *testing.T) {
	port := os.Getenv("SCAFFOLD_DISPOSABLE_PORT")
	if port == "" {
		t.Skip("run check-postgres.sh for an isolated database")
	}
	if len(port) > 5 || strings.Trim(port, "0123456789") != "" {
		t.Fatal("invalid port")
	}
	dsn := "postgres://postgres:" + os.Getenv("SCAFFOLD_TEST_PASSWORD") + "@127.0.0.1:" + port + "/scaffold_test?sslmode=disable"
	db, err := sql.Open("pgx", dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	schema, err := os.ReadFile("schema.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec(string(schema)); err != nil {
		t.Fatal(err)
	}
	handler := &Server{Client: Client{App{"cli_test", "dummy"}, mock{}}, DB: db, Origin: "https://app.test", Tenant: "company", Idle: time.Hour, Max: time.Hour * 8,
		Allowed: func(_ context.Context, p Person) bool { return p.Open == "A" || p.Open == "B" },
		Enabled: map[string]bool{"doc-read": true, "wiki-nodes": true},
		Probe: func(_ context.Context, p Person, cap string, tok Token) error {
			if p.Open != "A" || cap != "doc-read" || tok.Value != "A-grant" {
				return ErrProvider
			}
			return nil
		}}
	ts := httptest.NewTLSServer(handler)
	defer ts.Close()
	newClient := func() *http.Client {
		j, _ := cookiejar.New(nil)
		return &http.Client{Transport: ts.Client().Transport, Jar: j}
	}
	a, b := newClient(), newClient()
	call := func(c *http.Client, path, body string, want int) map[string]any {
		t.Helper()
		r, _ := http.NewRequest("POST", ts.URL+"/auth/"+path, strings.NewReader(body))
		r.Header.Set("Content-Type", "application/json")
		if body != "badOrigin" {
			r.Header.Set("Origin", "https://app.test")
		}
		r.Header.Set("X-Feishu-App", "1")
		resp, e := c.Do(r)
		if e != nil {
			t.Fatal(e)
		}
		defer resp.Body.Close()
		if resp.StatusCode != want {
			t.Fatalf("%s got %d want %d", path, resp.StatusCode, want)
		}
		var v map[string]any
		if e := json.NewDecoder(resp.Body).Decode(&v); e != nil {
			t.Fatal(e)
		}
		if v["access_token"] != nil || v["app_secret"] != nil {
			t.Fatal("token leakage")
		}
		return v
	}
	finish := func(c *http.Client, cap, code string, want int) string {
		t.Helper()
		challenge := call(c, "start?cap="+cap, "", 200)
		if cap == "" && len(challenge["scopeList"].([]any)) != 0 {
			t.Fatal("unnecessary grants")
		}
		body := fmt.Sprintf(`{"state":%q,"code":%q}`, challenge["state"], code)
		call(c, "finish", body, want)
		return body
	}
	exec := func(q string) {
		t.Helper()
		if _, err := db.Exec(q); err != nil {
			t.Fatal(err)
		}
	}
	t.Run("unauthorized", func(t *testing.T) {
		call(a, "me", "", 401)
		call(a, "start", "badOrigin", 403)
		finish(a, "", "other", 403)
		finish(a, "", "C", 403)
		finish(a, "", "expired", 502)
		call(a, "start?cap=doc-read", "", 401)
	})
	t.Run("stateBinding", func(t *testing.T) {
		s := call(a, "start", "", 200)["state"]
		data := fmt.Sprintf(`{"code":"A","state":%q}`, s)
		call(b, "finish", data, 401)
		call(a, "finish", data, 200)
		call(a, "finish", data, 401)
		call(a, "finish", `{"code":"A","open_id":"B"}`, 400)
	})
	t.Run("twoPeopleAndRestart", func(t *testing.T) {
		finish(b, "", "B", 200)
		// Fresh handler and fresh DB pool, same test database. Cookie jar stays in client.
		fresh, err := sql.Open("pgx", dsn)
		if err != nil {
			t.Fatal(err)
		}
		defer fresh.Close()
		h := *handler
		h.DB = fresh
		r, _ := http.NewRequest("POST", ts.URL+"/auth/me", nil)
		for _, v := range a.Jar.Cookies(r.URL) {
			r.AddCookie(v)
		}
		if p, err := h.Actor(r); err != nil || p.Open != "A" {
			t.Fatal("session not persistent")
		}
		if call(b, "me", "", 200)["open_id"] != "B" {
			t.Fatal("mixed users")
		}
	})
	t.Run("incremental", func(t *testing.T) {
		call(a, "start?cap=wiki-nodes", "", 409)
		call(a, "start?cap=doc-write", "", 403)
		finish(a, "doc-read", "A", 403)
		finish(a, "doc-read", "A-grant", 200)
		finish(b, "doc-read", "B-grant", 424)
		finish(a, "doc-read", "B-grant", 403)
		call(a, "me", "", 401)
	})
	t.Run("expiryLogout", func(t *testing.T) {
		finish(a, "", "A", 200)
		exec("UPDATE feishu_auth.session SET last_seen=now()-interval '30 minutes' WHERE open_id='A'")
		call(a, "me", "", 200)
		var slid bool
		if err := db.QueryRow("SELECT last_seen > now()-interval '1 minute' FROM feishu_auth.session WHERE open_id='A'").Scan(&slid); err != nil || !slid {
			t.Fatal("did not slide")
		}
		exec("UPDATE feishu_auth.session SET last_seen=now()-interval '61 minutes' WHERE open_id='A'")
		call(a, "me", "", 401)
		exec("UPDATE feishu_auth.session SET hard_end=now()-interval '1 second' WHERE open_id='B'")
		call(b, "me", "", 401)
		finish(b, "", "B", 200)
		call(b, "logout", "", 200)
		call(b, "me", "", 401)
	})
}

func TestExactGrant(t *testing.T) {
	s := "wiki:node:retrieve"
	start := Inventory{{"base:record:read", "tenant", 1}}
	after := Inventory{start[0], {s, "tenant", 1}}
	if !ExactChange(start, after, "tenant", s) {
		t.Fatal("exact scope rejected")
	}
	if ExactChange(start, after, "user", s) || ExactChange(start, append(after, Scope{"wiki:wiki", "tenant", 1}), "tenant", s) || ExactChange(start, after[1:], "tenant", s) {
		t.Fatal("unexpected scope delta")
	}
	if !(Inventory{{"wiki:wiki:readonly", "tenant", 1}}).MayOverlap("tenant", s) {
		t.Fatal("overlapping grant ignored")
	}
}
