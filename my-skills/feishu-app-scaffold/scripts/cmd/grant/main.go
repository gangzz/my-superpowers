// Local operator tool. No UI endpoint can launch registration or read QR data.
package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"example.org/feishu-app-scaffold/auth"
	"github.com/larksuite/oapi-sdk-go/v3/scene/registration"
	qr "github.com/skip2/go-qrcode"
)

var invalid = errors.New("无法确认已有应用、身份或权限，请检查本地配置")
var idPattern = regexp.MustCompile(`^cli_[a-zA-Z0-9]{6,64}$`)

type plan struct{ app, kind, scope string }

func (p plan) digest() string {
	h := sha256.Sum256([]byte(p.app + "\n" + p.kind + "\n" + p.scope))
	return hex.EncodeToString(h[:])[:16]
}
func (p plan) options(onQR func(*registration.QRCodeInfo)) (*registration.Options, error) {
	if !idPattern.MatchString(p.app) || p.scope == "" || onQR == nil {
		return nil, invalid
	}
	var scopes registration.AppAddonsScopes
	found := false
	for _, c := range auth.Catalog {
		if p.scope == c.Scope {
			found = true
		}
	}
	if !found {
		return nil, invalid
	}
	switch p.kind {
	case "tenant":
		scopes.Tenant = []string{p.scope}
	case "user":
		scopes.User = []string{p.scope}
	default:
		return nil, invalid
	}
	preset := false
	return &registration.Options{AppID: p.app, CreateOnly: false, Addons: &registration.AppAddons{Preset: &preset, Scopes: scopes}, OnQRCode: onQR}, nil
}

func render(p plan, q *registration.QRCodeInfo) (string, error) {
	u, err := url.Parse(q.URL)
	if err != nil || u.Scheme != "https" || u.User != nil || u.Fragment != "" || (u.Host != "accounts.feishu.cn" && u.Host != "open.feishu.cn") || q.ExpireIn <= 0 {
		return "", invalid
	}
	v, err := url.ParseQuery(u.RawQuery)
	if err != nil || len(v["clientID"]) != 1 || v.Get("clientID") != p.app || v.Has("createOnly") || len(v["addons"]) != 1 || v.Get("addons") == "" {
		return "", invalid
	}
	b, err := qr.Encode(q.URL, qr.Medium, 640)
	if err != nil {
		return "", invalid
	}
	dir, err := os.MkdirTemp("", "feishu-consent-*")
	if err != nil {
		return "", invalid
	}
	f := filepath.Join(dir, "approve.png")
	if err = os.WriteFile(f, b, 0600); err != nil {
		os.Remove(dir)
		return "", invalid
	}
	return f, nil
}
func clean(f string) {
	if f != "" {
		os.Remove(f)
		os.Remove(filepath.Dir(f))
	}
}

type registerFn func(context.Context, *registration.Options) (*registration.RegisterAppResult, error)

func request(ctx context.Context, p plan, register registerFn, show func(string, int)) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	var file string
	defer func() { clean(file) }()
	opts, err := p.options(func(q *registration.QRCodeInfo) {
		if q == nil || file != "" {
			cancel()
			return
		}
		f, err := render(p, q)
		if err != nil {
			cancel()
			return
		}
		file = f
		show(f, q.ExpireIn)
	})
	if err != nil {
		return err
	}
	res, err := register(ctx, opts)
	if err != nil || ctx.Err() != nil || file == "" || res == nil || res.ClientID != p.app {
		return errors.New("流程取消、过期或应用不匹配。先核对后台，禁止自动重试")
	}
	// The SDK may return application credentials. Never print or replace them.
	res.ClientSecret = ""
	return nil
}

func config(path string) (auth.App, error) {
	var a auth.App
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || info.Size() > 8192 {
		return a, invalid
	}
	b, err := os.ReadFile(path)
	if err != nil || json.Unmarshal(b, &a) != nil || !idPattern.MatchString(a.ID) || strings.TrimSpace(a.Secret) == "" {
		return auth.App{}, invalid
	}
	return a, nil
}
func run(ctx context.Context) error {
	capID := flag.String("cap", "", "doc-read, doc-write, wiki-spaces, wiki-nodes, base-search")
	kind := flag.String("identity", "", "tenant 或 user，必须明确")
	cred := flag.String("credentials", "", "已有应用私密 JSON 路径，只读")
	approve := flag.String("request", "", "经人工同意后填入本次计划摘要，才发起扫码")
	flag.Parse()
	cap, ok := auth.Catalog[*capID]
	if !ok || (*kind != "tenant" && *kind != "user") || flag.NArg() != 0 {
		return invalid
	}
	fmt.Printf("%s · %s · %s\n", cap.Label, *kind, cap.Scope)
	if *cred == "" && *approve == "" {
		fmt.Println("离线计划。未查询或授权。")
		return nil
	}
	app, err := config(*cred)
	if err != nil {
		return err
	}
	p := plan{app.ID, *kind, cap.Scope}
	c := auth.Client{App: app}
	inv, err := c.Inventory(ctx)
	if err != nil {
		return err
	}
	status := inv.Check(p.kind, p.scope)
	fmt.Printf("应用尾号 %s · 状态 %s\n", p.app[len(p.app)-4:], status)
	if status == "granted" {
		fmt.Println("应用侧已开通。另验本人授权与指定资源。")
		return nil
	}
	if status != "missing" {
		return errors.New("状态不明或待审核，请核对飞书后台")
	}
	if inv.MayOverlap(p.kind, p.scope) {
		return errors.New("已有权限可能覆盖当前操作，先验证具体接口与资源")
	}
	if *approve == "" {
		fmt.Println("尚未发起申请。计划摘要", p.digest())
		return nil
	}
	if *approve != p.digest() {
		return invalid
	}
	err = request(ctx, p, registration.RegisterApp, func(f string, ttl int) {
		fmt.Printf("核对原应用、身份类型和唯一新增权限。有创建、其他权限或不符请取消。\n临时二维码 %s（最多 %d 秒）\n", f, ttl)
	})
	if err != nil {
		return err
	}
	after, err := c.Inventory(ctx)
	if err != nil {
		return errors.New("扫码返回，原凭证复核失败。请检查配置，不自动覆盖凭证")
	}
	if after.Check(p.kind, p.scope) != "granted" {
		return errors.New("未确认生效。查版本及审核状态，勿重复提交")
	}
	if !auth.ExactChange(inv, after, p.kind, p.scope) {
		return errors.New("发现预期外权限变化，停止并人工核对，不自动回滚")
	}
	fmt.Println("原应用指定权限已生效。本人授权和具体资源仍待验证。")
	return nil
}
func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	ctx, cancel := context.WithTimeout(ctx, 30*time.Minute)
	defer cancel()
	if err := run(ctx); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
