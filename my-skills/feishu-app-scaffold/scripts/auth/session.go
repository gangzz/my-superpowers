package auth

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/url"
	"slices"
	"strings"
	"time"
)

// Mount at the configured HTTPS origin, under /auth/. All endpoints use POST.
// Allowed must re-evaluate current membership. No browser-supplied user IDs.
type Server struct {
	DB             *sql.DB
	Client         Client
	Origin, Tenant string
	Idle, Max      time.Duration
	Allowed        func(context.Context, Person) bool
	// Optional. Only explicitly enabled user capabilities can be requested.
	Enabled map[string]bool
	// Perform an authorized, read-only target probe using the short-lived token.
	Probe func(context.Context, Person, string, Token) error
}

func rnd() string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return base64.RawURLEncoding.EncodeToString(b)
}
func hash(s string) []byte { h := sha256.Sum256([]byte(s)); return h[:] }
func cookie(r *http.Request, k string) string {
	v, e := r.Cookie(k)
	if e != nil {
		return ""
	}
	return v.Value
}
func set(w http.ResponseWriter, k, v string, ttl int) {
	http.SetCookie(w, &http.Cookie{Name: k, Value: v, Path: "/auth/", HttpOnly: true, Secure: true, SameSite: http.SameSiteLaxMode, MaxAge: ttl})
}
func (s *Server) name() string { return "fs_" + s.Client.App.ID }
func (s *Server) valid(ctx context.Context, p Person) bool {
	return p.App == s.Client.App.ID && p.Tenant == s.Tenant && p.Open != "" && s.Allowed != nil && s.Allowed(ctx, p)
}
func (s *Server) revoke(ctx context.Context, id string) error {
	_, err := s.DB.ExecContext(ctx, "DELETE FROM feishu_auth.session WHERE sid_hash=$1 AND app_id=$2 AND tenant_key=$3", hash(id), s.Client.App.ID, s.Tenant)
	return err
}

// Actor must also be used on each protected endpoint under /auth/.
// Only real user activity should slide expiry, never a background timer.
func (s *Server) Actor(r *http.Request) (Person, error) {
	ctx := r.Context()
	sid := cookie(r, s.name())
	if sid == "" {
		return Person{}, http.ErrNoCookie
	}
	var p Person
	err := s.DB.QueryRowContext(ctx, `UPDATE feishu_auth.session SET last_seen=clock_timestamp()
 WHERE sid_hash=$1 AND app_id=$2 AND tenant_key=$3 AND hard_end>now()
 AND last_seen>now()-make_interval(secs=>$4) RETURNING app_id,tenant_key,open_id`,
		hash(sid), s.Client.App.ID, s.Tenant, s.Idle.Seconds()).Scan(&p.App, &p.Tenant, &p.Open)
	if err != nil {
		return Person{}, err
	}
	if !s.valid(ctx, p) {
		_ = s.revoke(ctx, sid)
		return Person{}, sql.ErrNoRows
	}
	return p, nil
}

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Type", "application/json")
	deny := func(code int) { w.WriteHeader(code); _, _ = w.Write([]byte(`{"ok":false}`)) }
	reply := func(x any) { _ = json.NewEncoder(w).Encode(x) }
	origin, e := url.Parse(s.Origin)
	if e != nil || origin.Scheme != "https" || origin.Host == "" || s.Tenant == "" || s.Client.App.ID == "" || s.Client.App.Secret == "" || s.DB == nil || s.Idle <= 0 || s.Max < s.Idle || s.Allowed == nil {
		deny(503)
		return
	}
	if r.Method != "POST" || r.Header.Get("Origin") != s.Origin || r.Header.Get("X-Feishu-App") != "1" {
		deny(403)
		return
	}
	ctx := r.Context()
	name := s.name()
	sid := cookie(r, name)
	switch r.URL.Path {
	case "/auth/me":
		p, err := s.Actor(r)
		if err != nil {
			deny(401)
			return
		}
		reply(p)
	case "/auth/logout":
		if s.revoke(ctx, sid) != nil {
			deny(503)
			return
		}
		set(w, name, "", -1)
		set(w, name+"_attempt", "", -1)
		reply(map[string]bool{"ok": true})
	case "/auth/start":
		purpose := r.URL.Query().Get("cap")
		scopes := []string{}
		if purpose != "" {
			cap, ok := Catalog[purpose]
			if !ok || !s.Enabled[purpose] || s.Probe == nil {
				deny(403)
				return
			}
			if _, err := s.Actor(r); err != nil {
				deny(401)
				return
			}
			inv, err := s.Client.Inventory(ctx)
			if err != nil {
				deny(502)
				return
			}
			if inv.Check("user", cap.Scope) != "granted" {
				deny(409)
				return
			}
			scopes = append(scopes, cap.Scope)
		} else {
			// Client re-entry must not retain a different person's old session.
			if err := s.revoke(ctx, sid); err != nil {
				deny(503)
				return
			}
			set(w, name, "", -1)
			sid = ""
		}
		state, binding := rnd(), rnd()
		_, err := s.DB.ExecContext(ctx, `INSERT INTO feishu_auth.attempt VALUES ($1,$2,$3,$4,$5,$6,now()+interval '3 minutes')`, hash(state), hash(binding), s.Client.App.ID, s.Tenant, purpose, hash(sid))
		if err != nil {
			deny(503)
			return
		}
		set(w, name+"_attempt", binding, 180)
		reply(map[string]any{"appID": s.Client.App.ID, "scopeList": scopes, "state": state})
	case "/auth/finish":
		var req struct {
			Code  string
			State string
		}
		dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 8192))
		dec.DisallowUnknownFields()
		if dec.Decode(&req) != nil || strings.TrimSpace(req.Code) == "" || req.State == "" {
			deny(400)
			return
		}
		var purpose string
		err := s.DB.QueryRowContext(ctx, `DELETE FROM feishu_auth.attempt WHERE state_hash=$1 AND binding_hash=$2 AND app_id=$3 AND tenant_key=$4 AND parent_hash=$5 AND expires_at>now() RETURNING purpose`, hash(req.State), hash(cookie(r, name+"_attempt")), s.Client.App.ID, s.Tenant, hash(sid)).Scan(&purpose)
		if err != nil {
			deny(401)
			return
		}
		set(w, name+"_attempt", "", -1)
		p, tok, err := s.Client.Identify(ctx, req.Code)
		if err != nil {
			deny(502)
			return
		}
		if !s.valid(ctx, p) {
			deny(403)
			return
		}
		if purpose != "" {
			current, err := s.Actor(r)
			if err != nil || current != p {
				_ = s.revoke(ctx, sid)
				set(w, name, "", -1)
				deny(403)
				return
			}
			if !s.Enabled[purpose] || s.Probe == nil || !slices.Contains(strings.Fields(tok.Scope), Catalog[purpose].Scope) {
				deny(403)
				return
			}
			if s.Probe(ctx, p, purpose, tok) != nil {
				deny(424)
				return
			}
			reply(map[string]any{"verified": purpose})
			return
		}
		id := rnd()
		_, err = s.DB.ExecContext(ctx, `INSERT INTO feishu_auth.session VALUES ($1,$2,$3,$4,now(),now()+make_interval(secs=>$5))`, hash(id), p.App, p.Tenant, p.Open, s.Max.Seconds())
		if err != nil {
			deny(503)
			return
		}
		set(w, name, id, int(s.Max.Seconds()))
		reply(p)
	default:
		deny(404)
	}
}
