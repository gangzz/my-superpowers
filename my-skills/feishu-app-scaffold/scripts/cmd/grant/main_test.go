package main

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/larksuite/oapi-sdk-go/v3/scene/registration"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

func TestQR(t *testing.T) {
	for _, kind := range []string{"tenant", "user"} {
		t.Run(kind, func(t *testing.T) {
			p := plan{"cli_testonly123", kind, "wiki:node:retrieve"}
			fake := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Method != "POST" || r.URL.Path != "/oauth/v1/app/registration" {
					t.Error("wrong request")
					w.WriteHeader(400)
					return
				}
				switch r.FormValue("action") {
				case "begin":
					fmt.Fprint(w, `{"device_code":"only-a-test","verification_uri_complete":"https://accounts.feishu.cn/page/launcher?mock=1","expire_in":30}`)
				case "poll":
					fmt.Fprint(w, `{"client_id":"cli_testonly123","client_secret":"test-no-credential"}`)
				default:
					t.Error("unexpected SDK call")
				}
			}))
			defer fake.Close()
			reg := func(ctx context.Context, o *registration.Options) (*registration.RegisterAppResult, error) {
				if o.CreateOnly || o.AppID != p.app || o.AppPreset != nil || o.Addons.Preset == nil || *o.Addons.Preset {
					t.Fatal("unsafe plan")
				}
				o.Domain = fake.URL
				o.LarkDomain = fake.URL
				return registration.RegisterApp(ctx, o)
			}
			var path string
			err := request(t.Context(), p, reg, func(file string, ttl int) {
				path = file
				data, err := os.ReadFile(file)
				if err != nil || ttl != 30 || len(data) < 128 || string(data[1:4]) != "PNG" {
					t.Fatal("missing QR")
				}
				if info, _ := os.Stat(file); info.Mode().Perm() != 0600 {
					t.Fatal("public QR")
				}
				if dir := os.Getenv("SYNTHETIC_QR_DIR"); dir != "" {
					if err := os.WriteFile(dir+"/"+kind+".png", data, 0600); err != nil {
						t.Fatal(err)
					}
				}
			})
			if err != nil || path == "" {
				t.Fatal(err)
			}
			if _, err := os.Stat(path); !os.IsNotExist(err) {
				t.Fatal("QR left on disk")
			}
		})
	}
}
func TestGuard(t *testing.T) {
	p := plan{"cli_testonly123", "tenant", "wiki:node:retrieve"}
	for _, url := range []string{"https://bad.invalid/", "https://accounts.feishu.cn/?clientID=cli_other&addons=a", "https://accounts.feishu.cn/?clientID=cli_testonly123&createOnly=true&addons=a"} {
		if _, err := render(p, &registration.QRCodeInfo{URL: url, ExpireIn: 5}); err == nil {
			t.Fatal("invalid redirect")
		}
	}
	for _, bad := range []plan{{"", p.kind, p.scope}, {p.app, p.kind, "wiki:wiki"}, {p.app, "", p.scope}} {
		if _, err := bad.options(func(*registration.QRCodeInfo) {}); err == nil {
			t.Fatal("invalid plan")
		}
	}
	for _, tc := range []struct {
		app    string
		denied bool
	}{{"cli_other", false}, {p.app, true}} {
		err := request(t.Context(), p, func(ctx context.Context, o *registration.Options) (*registration.RegisterAppResult, error) {
			o.OnQRCode(&registration.QRCodeInfo{URL: "https://accounts.feishu.cn/?clientID=" + p.app + "&addons=a", ExpireIn: 5})
			if tc.denied {
				return nil, fmt.Errorf("sensitive details")
			}
			return &registration.RegisterAppResult{ClientID: tc.app}, nil
		}, func(string, int) {})
		if err == nil || strings.Contains(err.Error(), "sensitive") {
			t.Fatal("consent mismatch")
		}
	}
	if p.digest() == (plan{p.app, "user", p.scope}).digest() {
		t.Fatal("wrong identity")
	}
}
func TestConfig(t *testing.T) {
	f := t.TempDir() + "/app.json"
	b, _ := json.Marshal(map[string]string{"app_id": "cli_example1", "app_secret": "synthetic"})
	if err := os.WriteFile(f, b, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := config(f); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(f, 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := config(f); err == nil {
		t.Fatal("world readable config")
	}
}
