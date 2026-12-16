package main

import (
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	core "github.com/larksuite/oapi-sdk-go/v3/core"
	"github.com/larksuite/oapi-sdk-go/v3/scene/registration"
	"io"
	"net/http"
	"reflect"
	"strings"
	"testing"
	"time"
)

const appID = "cli_synthetic"
const owner = "ou_synthetic"
const site = "https://stock-count.apps.example.org/"

type fake struct {
	t                                         *testing.T
	writes                                    []string
	scopes, pc, other                         string
	redirect, live, draft, audit, fail, wrong bool
	autoDraft                                 bool
	bot, fixed, stuck, lag                    bool
	drift                                     string
	onRead                                    func(*fake)
}

func (f *fake) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.URL.Host != "open.feishu.cn" {
		f.t.Fatal("non-Feishu request")
	}
	path := r.URL.Path
	data := `{}`
	respond := func(b string) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(b)), Header: http.Header{"Content-Type": {"application/json"}}}, nil
	}
	if path == core.TenantAccessTokenInternalUrlPath {
		return respond(`{"code":0,"tenant_access_token":"fake","expire":7200}`)
	}
	if r.Header.Get("Authorization") != "Bearer fake" {
		f.t.Fatal("wrong token")
	}
	const base = "/open-apis/application/"
	const read = base + "v6/applications/" + appID
	const write = base + "v7/applications/" + appID
	var want string
	if r.Method == "GET" && path == read && f.onRead != nil {
		f.onRead(f)
	}
	version, id := "1.0.1", "v1"
	if f.live {
		version, id = "1.0.2", "v2"
	}
	if f.fixed {
		version, id = "1.0.3", "v3"
	}
	switch r.Method + " " + path {
	case "GET " + base + "v6/scopes":
		data = `{"scopes":` + f.scopes + `}`
	case "GET " + read:
		a := map[string]any{"app_id": appID, "app_name": "仓库盘点", "creator_id": owner, "pc_default_ability": f.pc}
		if f.wrong {
			a["app_id"] = "cli_other"
		}
		if f.redirect {
			a["redirect_urls"] = []string{site}
		}
		if f.other != "" {
			a["redirect_urls"] = []string{f.other}
		}
		if f.audit {
			a["unaudit_version_id"] = "pending"
		}
		if f.drift == "reviewing" {
			a["unaudit_version_id"] = "v2"
		}
		a["online_version_id"] = id
		a["status"] = 1
		a["mobile_default_ability"] = "bot"
		if f.live && (!f.bot || f.fixed && !f.stuck) {
			a["mobile_default_ability"] = "web_app"
		}
		if f.live && f.drift == "pc" {
			a["pc_default_ability"] = "gadget"
		}
		if f.live && f.drift == "pending" {
			a["unaudit_version_id"] = "v-next"
		}
		b, _ := json.Marshal(a)
		data = `{"app":` + string(b) + "}"
	case "GET " + read + "/app_versions":
		rows := []map[string]any{{"app_id": appID, "version_id": id, "version": version, "status": 1}}
		if f.draft || (f.live && f.drift == "draft") {
			rows = append(rows, map[string]any{"app_id": appID, "version_id": "draft", "version": "1.1.0", "status": 4})
		}
		b, _ := json.Marshal(rows)
		data = `{"items":` + string(b) + `,"has_more":false}`
	case "GET " + read + "/app_versions/" + id:
		v := map[string]any{"app_id": appID, "app_name": "仓库盘点", "version_id": id, "version": version, "status": 1}
		if f.live {
			url := site
			if f.drift == "url" {
				url = "https://other.invalid/"
			}
			v["ability"] = map[string]any{"web_app": map[string]string{"mobile_url": url}}
			ids := []string{owner}
			note := ""
			if f.fixed {
				ids = []string{}
				note = releaseNote
			}
			if f.drift == "visible" {
				ids = append(ids, "ou_other")
			}
			if f.drift == "receipt" {
				v["version_id"] = "different"
			}
			vis := map[string]any{"visible_list": map[string]any{"open_ids": ids, "department_ids": []string{}, "group_ids": []string{}}}
			v["remark"] = map[string]any{"visibility": vis, "update_remark": note}
			scopes := []map[string]any{}
			for _, scope := range []string{selfScope, patchScope} {
				scopes = append(scopes, map[string]any{"scope": scope, "token_types": []string{"tenant"}})
			}
			if f.drift == "scope" {
				scopes[0]["token_types"] = []string{"user"}
			}
			v["scopes"] = scopes
		}
		b, _ := json.Marshal(v)
		data = `{"app_version":` + string(b) + `}`
	case "PATCH " + write + "/ability":
		want = `{"web_app":{"enable":true,"mobile_url":"` + site + `"}}`
	case "PATCH " + write + "/config":
		if r.URL.Query().Get("user_id_type") != "open_id" {
			f.t.Fatal("owner ID type")
		}
		want = `{"visibility":{"is_visible_to_all":false,"visible_list":{"user_ids":["ou_synthetic"]}}`
		if !f.redirect {
			want += `,"security":{"add":{"redirect_urls":["` + site + `"]}}`
		}
		want += "}"
		f.redirect = true
		if f.autoDraft {
			f.draft = true
		}
	case "POST " + write + "/publish":
		want = `{"mobile_default_ability":"web_app","remark":"仅创建者使用手机工作台登录","changelog":"手机工作台登录并显示本人身份"`
		if f.pc != "" {
			want += `,"pc_default_ability":"` + f.pc + `"`
		}
		next := "1.0.2"
		data = `{"version_id":"v2","version":"1.0.2"}`
		if f.live {
			next = "1.0.3"
			data = `{"version_id":"v3","version":"1.0.3"}`
			f.fixed = true
		}
		if !f.draft {
			want += `,"version":"` + next + `"`
		}
		want += "}"
		f.draft = false
		if !f.lag && !f.fail {
			f.live = true
		}
	default:
		f.t.Fatalf("unexpected route %s %s", r.Method, path)
	}
	if want != "" {
		var a, b any
		if json.NewDecoder(r.Body).Decode(&a) != nil || json.Unmarshal([]byte(want), &b) != nil || !reflect.DeepEqual(a, b) {
			f.t.Fatalf("unexpected body %v, want %s", a, want)
		}
		f.writes = append(f.writes, path[strings.LastIndex(path, "/")+1:])
		if f.fail && strings.HasSuffix(path, "publish") {
			return respond(`{"code":210302,"msg":"sensitive_text"}`)
		}
	}
	return respond(`{"code":0,"data":` + data + `}`)
}

const granted = `[{"scope_name":"application:application:self_manage","scope_type":"tenant","grant_status":1},{"scope_name":"application:application:patch","scope_type":"tenant","grant_status":1}]`

func testApp(t *testing.T) (*operator, *fake) {
	t.Helper()
	t.Chdir(t.TempDir())
	r := receipt{Bind: true, Owners: []string{owner}}
	r.App.ID = appID
	r.App.Secret = "fake"
	if !r.valid(fmt.Sprintf("%x", sha256.Sum256([]byte(appID)))) || r.valid(strings.Repeat("0", 64)) {
		t.Fatal("receipt lock")
	}
	f := &fake{t: t, scopes: granted, pc: "bot"}
	o := client(r, "stock-count", "apps.example.org", "仓库盘点", &http.Client{Transport: f})
	o.pollDelays = make([]time.Duration, len(o.pollDelays))
	return o, f
}

func TestPollRelease(t *testing.T) {
	for _, mode := range []string{"sync", "review", "timeout", "approval", "correction", "unrelated", "bot-lag", "both-lag", "fixed-lag"} {
		t.Run(mode, func(t *testing.T) {
			o, f := testApp(t)
			f.lag = mode != "correction" && mode != "bot-lag" && mode != "fixed-lag"
			f.bot = !f.lag
			reads := 0
			f.onRead = func(f *fake) {
				if len(f.writes) < 3 || (mode == "correction" || mode == "fixed-lag") && len(f.writes) < 4 {
					return
				}
				reads++
				switch mode {
				case "review", "approval":
					f.drift = "reviewing"
					if mode == "review" && reads == 3 {
						f.drift = ""
						f.live = true
					}
				case "sync":
					f.live = reads == 3
				case "bot-lag":
					f.bot = reads == 1
				case "both-lag":
					f.live, f.bot = reads >= 2, reads == 2
				case "fixed-lag":
					f.stuck = reads < 3
				case "correction":
					f.fixed = reads >= 3
				case "unrelated":
					f.audit = true
				}
			}
			err := o.execute(t.Context(), "web-publish", "digest")
			want := 3
			switch mode {
			case "timeout", "approval":
				want = 1 + len(o.pollDelays)
				if mode == "timeout" && err != syncing || mode == "approval" && err != reviewing {
					t.Fatalf("timeout %v", err)
				}
			case "unrelated":
				want = 1
				if err == nil {
					t.Fatal("unrelated audit")
				}
			default:
				if mode == "bot-lag" {
					want = 2
				}
				if err != nil {
					t.Fatal(err)
				}
			}
			writes := "ability,config,publish"
			if mode == "correction" || mode == "fixed-lag" {
				writes += ",publish"
			}
			if reads != want || strings.Join(f.writes, ",") != writes {
				t.Fatalf("%d reads, %v writes", reads, f.writes)
			}
		})
	}
}
func TestWebRelease(t *testing.T) {
	o, f := testApp(t)
	call := func(action string) error { return o.execute(t.Context(), action, "digest") }
	if err := call("web-status"); err != nil || len(f.writes) > 0 {
		t.Fatalf("status %v", err)
	}
	if err := call("web-configure"); err != nil {
		t.Fatal(err)
	}
	f.lag = true
	if err := call("web-publish"); err == nil {
		t.Fatal("accepted before version was online")
	}
	if err := call("web-publish"); err == nil {
		t.Fatal("repeated submission")
	}
	f.live = true
	if err := call("web-publish"); err != nil {
		t.Fatal(err)
	}
	if strings.Join(f.writes, ",") != "ability,config,publish" {
		t.Fatal(f.writes)
	}
}
func TestWebGuards(t *testing.T) {
	for _, mode := range []string{"wrong", "other", "draft", "pending", "missing", "scope", "denied", "failure", "live"} {
		t.Run(mode, func(t *testing.T) {
			o, f := testApp(t)
			switch mode {
			case "wrong":
				f.wrong = true
			case "other":
				f.other = "https://other.invalid/"
			case "draft":
				f.draft = true
			case "pending":
				f.audit = true
			case "missing":
				f.scopes = `[]`
			case "scope":
				f.scopes = strings.Replace(granted, selfScope, "contact:other", 1)
			case "denied":
				f.scopes = strings.Replace(granted, `"grant_status":1`, `"grant_status":2`, 1)
			case "failure":
				f.fail = true
				f.pc = ""
				f.redirect = true
			case "live":
				f.live = true
				f.redirect = true
			}
			err := o.execute(t.Context(), "web-publish", "digest")
			if mode == "live" {
				if err != nil {
					t.Fatal(err)
				}
			} else if err == nil || strings.Contains(err.Error(), "sensitive_text") {
				t.Fatalf("did not safely stop %v", err)
			}
			if mode == "failure" {
				if e := o.execute(t.Context(), "web-publish", "digest"); e == nil || len(f.writes) != 3 {
					t.Fatal("duplicate publish")
				}
			} else if len(f.writes) != 0 {
				t.Fatal(f.writes)
			}
		})
	}
}

func TestAlreadyLiveNeedsNoWriteConsent(t *testing.T) {
	o, f := testApp(t)
	f.live, f.redirect = true, true
	f.scopes = `[{"scope_name":"application:application:self_manage","grant_status":1}]`
	if err := o.execute(t.Context(), "web-status", "digest"); err != nil || len(f.writes) != 0 {
		t.Fatalf("unexpected write or failure: %v", err)
	}
	f.scopes = strings.Replace(granted, "tenant", "user", 1)
	if err := o.execute(t.Context(), "web-status", "digest"); err == nil {
		t.Fatal("user scope accepted as tenant scope")
	}
}
func TestManagementConsent(t *testing.T) {
	o, f := testApp(t)
	f.scopes = `[{"scope_name":"application:application:self_manage","scope_type":"tenant","grant_status":1}]`
	missing, e := o.missing(t.Context())
	if e != nil || !reflect.DeepEqual(missing, []string{patchScope}) {
		t.Fatal(missing, e)
	}
	var b bytes.Buffer
	z := gzip.NewWriter(&b)
	z.Write([]byte(`{"preset":false,"scopes":{"tenant":["application:application:patch"]}}`))
	z.Close()
	u := "https://accounts.feishu.cn/confirm?clientID=" + appID + "&addons=" + base64.RawURLEncoding.EncodeToString(b.Bytes())
	if !validQR(u, appID, missing) || validQR(u, "cli_other", missing) || validQR(u, appID, []string{selfScope}) || validQR(u+"&createOnly=true", appID, missing) {
		t.Fatal("QR did not enforce target and scopes")
	}
	e = o.authorize(t.Context(), missing, func(ctx context.Context, opt *registration.Options) (*registration.RegisterAppResult, error) {
		if opt.AppID != appID || opt.CreateOnly || len(opt.Addons.Scopes.User) > 0 || !reflect.DeepEqual(opt.Addons.Scopes.Tenant, missing) {
			t.Fatal("unexpected grant")
		}
		opt.OnQRCode(&registration.QRCodeInfo{URL: u, ExpireIn: 120})
		f.scopes = granted
		return &registration.RegisterAppResult{ClientID: appID}, nil
	})
	if e != nil || len(f.writes) != 0 {
		t.Fatal(e)
	}
}

func TestMobileBotAfterPublishedWeb(t *testing.T) {
	o, f := testApp(t)
	f.bot = true
	f.autoDraft = true
	if err := o.execute(t.Context(), "web-publish", "digest"); err != nil {
		t.Fatal(err)
	}
	m, err := load("digest")
	if err != nil || !m.FixAttempted || m.FixedVersion != "1.0.3" || m.SubmittedVersion != "1.0.2" {
		t.Fatalf("receipt %v, %v", m, err)
	}
	if err = o.execute(t.Context(), "web-status", "digest"); err != nil {
		t.Fatal(err)
	}
	if err = o.execute(t.Context(), "web-publish", "digest"); err != nil {
		t.Fatal(err)
	}
	if !f.fixed || strings.Join(f.writes, ",") != "ability,config,publish,publish" {
		t.Fatal(f.writes)
	}
}

func TestMobileFixStopsOnConflictOrSecondBot(t *testing.T) {
	for _, mode := range []string{"stuck", "url", "draft", "scope", "pc", "pending", "visible", "receipt"} {
		t.Run(mode, func(t *testing.T) {
			o, f := testApp(t)
			f.bot = true
			f.drift = mode
			f.stuck = mode == "stuck"
			for range 2 {
				if err := o.execute(t.Context(), "web-publish", "digest"); err == nil {
					t.Fatal("accepted invalid entry")
				}
			}
			expected := "ability,config,publish"
			if f.stuck {
				expected += ",publish"
			}
			if strings.Join(f.writes, ",") != expected {
				t.Fatal(f.writes)
			}
		})
	}
}
func TestStatusNeverRepublishes(t *testing.T) {
	o, f := testApp(t)
	f.lag, f.bot = true, true
	if err := o.execute(t.Context(), "web-publish", "digest"); err == nil {
		t.Fatal("unconfirmed release")
	}
	f.live, f.lag = true, false
	if err := o.execute(t.Context(), "web-status", "digest"); err != nil {
		t.Fatal(err)
	}
	if f.fixed || len(f.writes) != 3 {
		t.Fatal("read-only action published")
	}
	if err := o.execute(t.Context(), "web-publish", "digest"); err != nil || !f.fixed {
		t.Fatalf("resume: %v", err)
	}
}
func TestNextPatch(t *testing.T) {
	v, e := nextPatch([]string{"2.5.99", "2.11.9", "2.7.42"})
	if e != nil || v != "2.11.10" {
		t.Fatal(v, e)
	}
	for _, v := range []string{"v2", "3.1.", "1.0.a", "-1.0.0", "2.003.2"} {
		if _, e := nextPatch([]string{v}); e == nil {
			t.Fatal(v)
		}
	}
}
