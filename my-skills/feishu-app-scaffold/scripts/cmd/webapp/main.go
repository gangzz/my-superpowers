// One-shot operator for the scaffold's first Feishu web release.
// Run in the app's private directory. No credentials leave the host.
package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	core "github.com/larksuite/oapi-sdk-go/v3/core"
	v6 "github.com/larksuite/oapi-sdk-go/v3/service/application/v6"
	v7 "github.com/larksuite/oapi-sdk-go/v3/service/application/v7"
)

const (
	selfScope  = "application:application:self_manage"
	patchScope = "application:application:patch"
)

var identityError = errors.New("原应用回执或绑定不一致，停止，不重新注册")
var unknown = errors.New("缺少有效的飞书响应，先查状态，不重发写入")
var reviewing = errors.New("等待审批 · 本次版本仍在审核，仅查询状态，不重复提交")
var syncing = errors.New("等待同步 · 本次版本尚未同步，仅查询状态，不重复提交")

type receipt struct {
	App struct {
		ID     string `json:"app_id"`
		Secret string `json:"app_secret"`
	} `json:"app"`
	Bind   bool     `json:"bind_registration_owner"`
	Owners []string `json:"pilot_open_ids"`
}
type operator struct {
	read                  *v6.V6
	write                 *v7.V7
	id, owner, site, name string
	pollDelays            []time.Duration
}

func value[T any](p *T) (v T) {
	if p != nil {
		return *p
	}
	return
}
func ptr[T any](v T) *T { return &v }
func (r receipt) valid(fp string) bool {
	return r.Bind && len(r.Owners) == 1 && regexp.MustCompile(`^ou_[A-Za-z0-9_-]{1,97}$`).MatchString(r.Owners[0]) &&
		regexp.MustCompile(`^cli_[A-Za-z0-9_-]{1,96}$`).MatchString(r.App.ID) &&
		strings.TrimSpace(r.App.Secret) != "" && fmt.Sprintf("%x", sha256.Sum256([]byte(r.App.ID))) == fp
}
func client(r receipt, slug, domain, name string, h *http.Client) *operator {
	cfg := &core.Config{BaseUrl: "https://open.feishu.cn", AppId: r.App.ID, AppSecret: r.App.Secret,
		AppType: core.AppTypeSelfBuilt, EnableTokenCache: true, HttpClient: h, LogLevel: core.LogLevelError + 1}
	core.NewLogger(cfg)
	core.NewCache(cfg)
	core.NewSerialization(cfg)
	return &operator{v6.New(cfg), v7.New(cfg), r.App.ID, r.Owners[0], "https://" + slug + "." + domain + "/", name,
		[]time.Duration{2 * time.Second, 3 * time.Second, 5 * time.Second, 8 * time.Second, 12 * time.Second, 15 * time.Second}}
}

// Never surface raw SDK errors, API response bodies, redirects, or tokens.
func result(step string, resp *core.ApiResp, code int) error {
	if resp == nil || resp.StatusCode != 200 || code != 0 {
		if code == 210302 {
			return errors.New("等待审批 · 已有版本在审核，禁止重复提交")
		}
		return fmt.Errorf("%s未成功，飞书业务码 %d，仅核实这一步", step, code)
	}
	var raw struct {
		Code *int `json:"code"`
	}
	if json.Unmarshal(resp.RawBody, &raw) != nil || raw.Code == nil || *raw.Code != 0 {
		return unknown
	}
	return nil
}
func (o *operator) missing(ctx context.Context) ([]string, error) {
	res, e := o.read.Scope.List(ctx)
	if e != nil || res == nil {
		return nil, unknown
	}
	if e = result("读取权限", res.ApiResp, res.Code); e != nil {
		return nil, e
	}
	if res.Data == nil || res.Data.Scopes == nil {
		return nil, unknown
	}
	granted := map[string]bool{}
	for _, s := range res.Data.Scopes {
		// The documented v6 list may omit scope_type. Never switch to a user token.
		if s == nil || (s.ScopeType != nil && *s.ScopeType != "tenant") || (value(s.ScopeName) != selfScope && value(s.ScopeName) != patchScope) || granted[value(s.ScopeName)] {
			return nil, errors.New("权限超出新建应用约定或返回异常，停止自动发布")
		}
		if value(s.GrantStatus) != 1 {
			return nil, errors.New("管理权限尚未生效，核实授权或审批状态，勿重复申请")
		}
		granted[*s.ScopeName] = true
	}
	var missing []string
	for _, s := range []string{selfScope, patchScope} {
		if !granted[s] {
			missing = append(missing, s)
		}
	}
	return missing, nil
}

type snapshot struct {
	online, version, pc, draft, next           string
	redirect, home, visible, visibilityOmitted bool
	mobile, bot, enabled, clean, note          bool
}

const releaseNote = "手机工作台登录并显示本人身份"

func (s snapshot) ready() bool {
	return s.online != "" && s.enabled && s.redirect && s.home && s.mobile && s.clean && s.draft == ""
}

// Only increment a confirmed three-part version. Never guess around an unrelated draft.
func nextPatch(versions []string) (string, error) {
	max := [3]int{}
	for _, v := range versions {
		parts := strings.Split(v, ".")
		if len(parts) != 3 {
			return "", unknown
		}
		var n [3]int
		for i, part := range parts {
			x, e := strconv.ParseUint(part, 10, 31)
			if e != nil || strconv.FormatUint(x, 10) != part {
				return "", unknown
			}
			n[i] = int(x)
		}
		if slices.Compare(n[:], max[:]) > 0 {
			max = n
		}
	}
	if len(versions) == 0 {
		return "1.0.0", nil
	}
	if max[2] == 2147483647 {
		return "", unknown
	}
	return fmt.Sprintf("%d.%d.%d", max[0], max[1], max[2]+1), nil
}

func managementOnly(v *v6.ApplicationAppVersion) bool {
	if len(v.Events)+len(v.EventInfos) != 0 || len(v.Scopes) != 2 {
		return false
	}
	seen := map[string]bool{}
	for _, scope := range v.Scopes {
		if scope == nil || !slices.Equal(scope.TokenTypes, []string{"tenant"}) {
			return false
		}
		seen[value(scope.Scope)] = true
	}
	return seen[selfScope] && seen[patchScope]
}

// Some responses omit is_all=false. A later release with no visibility change
// can contain an empty list. Neither response proves the final administrator policy.
func (s *snapshot) readVisibility(v *v6.ApplicationAppVersion, owner string) {
	s.visibilityOmitted = true
	if v.Remark == nil || v.Remark.Visibility == nil {
		return
	}
	vis := v.Remark.Visibility
	users := value(vis.VisibleList)
	excluded := value(vis.InvisibleList)
	if value(vis.IsAll) || len(users.DepartmentIds)+len(users.GroupIds)+len(excluded.OpenIds)+len(excluded.GroupIds)+len(excluded.DepartmentIds) != 0 {
		s.visibilityOmitted = false
		return
	}
	s.visible = slices.Equal(users.OpenIds, []string{owner})
	s.visibilityOmitted = vis.IsAll == nil && len(users.OpenIds) == 0
}

func (o *operator) inspect(ctx context.Context) (snapshot, error) {
	return o.inspectRelease(ctx, "")
}

func (o *operator) inspectRelease(ctx context.Context, expected string) (snapshot, error) {
	var s snapshot
	r, e := o.read.Application.Get(ctx, v6.NewGetApplicationReqBuilder().AppId(o.id).Lang("zh_cn").UserIdType("open_id").Build())
	if e != nil || r == nil {
		return s, unknown
	}
	if e = result("读取本应用", r.ApiResp, r.Code); e != nil {
		return s, e
	}
	if r.Data == nil || r.Data.App == nil {
		return s, unknown
	}
	a := r.Data.App
	if value(a.AppId) != o.id || value(a.CreatorId) != o.owner || value(a.AppName) != o.name {
		return s, identityError
	}
	if value(a.UnauditVersionId) != "" {
		if value(a.UnauditVersionId) == expected {
			return s, reviewing
		}
		return s, errors.New("等待审批 · 已有版本正在审核，不重复提交")
	}
	s.pc = value(a.PcDefaultAbility)
	if s.pc != "" && s.pc != "web_app" && s.pc != "bot" && s.pc != "gadget" {
		return s, errors.New("无法保留现有桌面默认能力")
	}
	s.online = value(a.OnlineVersionId)
	s.redirect = slices.Contains(a.RedirectUrls, o.site)
	if len(a.RedirectUrls) > 1 || (len(a.RedirectUrls) > 0 && !s.redirect) {
		return s, errors.New("发现其他重定向地址，保留原配置并暂停")
	}
	s.mobile = value(a.MobileDefaultAbility) == "web_app"
	s.bot = value(a.MobileDefaultAbility) == "bot"
	s.enabled = value(a.Status) == 1
	list, e := o.read.ApplicationAppVersion.List(ctx, v6.NewListApplicationAppVersionReqBuilder().AppId(o.id).Lang("zh_cn").UserIdType("open_id").Order(0).PageSize(20).Build())
	if e != nil || list == nil {
		return s, unknown
	}
	if e = result("读取版本", list.ApiResp, list.Code); e != nil {
		return s, e
	}
	if list.Data == nil || list.Data.Items == nil || value(list.Data.HasMore) {
		return s, unknown
	}
	var current *v6.ApplicationAppVersion
	var versions []string
	for _, v := range list.Data.Items {
		if v == nil || value(v.AppId) != o.id || value(v.VersionId) == "" {
			return s, identityError
		}
		if value(v.Status) != v6.AppVersionStatusUnaudit {
			versions = append(versions, value(v.Version))
		}
		switch value(v.Status) {
		case v6.AppVersionStatusUnderAudit:
			if *v.VersionId == expected {
				return s, reviewing
			}
			return s, errors.New("等待审批 · 已有版本正在审核，不重复提交")
		case v6.AppVersionStatusUnaudit:
			if s.draft != "" || len(v.Events)+len(v.EventInfos) > 0 {
				return s, errors.New("待发布版本存在额外变更，暂停")
			}
			for _, scope := range v.Scopes {
				if scope == nil || (value(scope.Scope) != selfScope && value(scope.Scope) != patchScope) || slices.Contains(scope.TokenTypes, "user") {
					return s, errors.New("草稿出现额外权限，暂停")
				}
			}
			s.draft = *v.VersionId
		case v6.AppVersionStatusReject:
			if *v.VersionId == expected {
				return s, errors.New("本次版本已被拒绝，停止等待")
			}
			continue
		case v6.AppVersionStatusAudited:
		default:
			return s, unknown
		}
		if *v.VersionId != s.online {
			continue
		}
		if value(v.Status) != v6.AppVersionStatusAudited || current != nil {
			return s, unknown
		}
		current = v
	}
	s.next, e = nextPatch(versions)
	if e != nil {
		return s, e
	}
	if s.online == "" {
		return s, nil
	}
	if current == nil && s.online == expected && s.draft == "" {
		return s, syncing
	}
	if current == nil || !regexp.MustCompile(`^[a-zA-Z0-9_-]+$`).MatchString(s.online) {
		return s, unknown
	}
	detail, e := o.read.ApplicationAppVersion.Get(ctx, v6.NewGetApplicationAppVersionReqBuilder().AppId(o.id).
		VersionId(s.online).Lang("zh_cn").UserIdType("open_id").Build())
	if e != nil || detail == nil {
		return s, unknown
	}
	if e = result("读取线上版本详情", detail.ApiResp, detail.Code); e != nil {
		return s, e
	}
	if detail.Data == nil || detail.Data.AppVersion == nil {
		return s, unknown
	}
	v := detail.Data.AppVersion
	if value(v.AppId) != o.id || value(v.VersionId) != s.online || value(v.Status) != v6.AppVersionStatusAudited ||
		value(v.Version) != value(current.Version) || value(v.AppName) != o.name {
		return s, identityError
	}
	s.version = *v.Version
	s.clean = managementOnly(v)
	if v.Ability != nil && v.Ability.WebApp != nil {
		s.home = value(v.Ability.WebApp.MobileUrl) == o.site
	}
	if v.Remark != nil {
		s.note = value(v.Remark.UpdateRemark) == releaseNote
	}
	s.readVisibility(v, o.owner)
	return s, nil
}

func (o *operator) configure(ctx context.Context, s snapshot) error {
	if !s.home {
		fmt.Println("进行中 · 设置网页应用移动端主页")
		ability := &v7.PatchApplicationAbilityReqBody{WebApp: &v7.AppAbilityWeb{Enable: ptr(true), MobileUrl: &o.site}}
		r, e := o.write.ApplicationAbility.Patch(ctx, v7.NewPatchApplicationAbilityReqBuilder().AppId(o.id).Body(ability).Build())
		if e != nil || r == nil {
			return unknown
		}
		if e = result("配置移动端主页", r.ApiResp, r.Code); e != nil {
			return e
		}
		fmt.Println("已完成 · 移动端主页配置已提交")
	}
	if s.redirect && s.visible {
		return nil
	}
	fmt.Println("进行中 · 核对重定向与仅创建者可见范围")
	body := &v7.PatchApplicationConfigReqBody{}
	if !s.redirect {
		body.Security = &v7.AppConfigSecurity{Add: &v7.AppConfigSecurityItem{RedirectUrls: []string{o.site}}}
	}
	if !s.visible {
		body.Visibility = &v7.AppConfigVisibility{IsVisibleToAll: ptr(false), VisibleList: &v7.AppVisibilityIdList{UserIds: []string{o.owner}}}
	}
	r, e := o.write.ApplicationConfig.Patch(ctx, v7.NewPatchApplicationConfigReqBuilder().AppId(o.id).UserIdType("open_id").Body(body).Build())
	if e != nil || r == nil {
		return unknown
	}
	if e = result("配置重定向和可见范围", r.ApiResp, r.Code); e != nil {
		return e
	}
	fmt.Println("已完成 · 重定向和可见范围配置已提交")
	return nil
}

func (o *operator) publish(ctx context.Context, pc, number string) (string, string, error) {
	body := &v7.CreateApplicationPublishReqBody{MobileDefaultAbility: ptr(v7.CreateApplicationPublishMobileDefaultAbilityWebApp),
		Remark: ptr("仅创建者使用手机工作台登录"), Changelog: ptr(releaseNote)}
	// Feishu may submit an existing draft as-is. Only specify a new number without a draft.
	if number != "" {
		body.Version = &number
	}
	if pc != "" {
		body.PcDefaultAbility = &pc
	}
	r, e := o.write.ApplicationPublish.Create(ctx, v7.NewCreateApplicationPublishReqBuilder().AppId(o.id).Body(body).Build())
	if e != nil || r == nil {
		return "", "", unknown
	}
	if r.Code == 210304 && pc == "" {
		return "", "", errors.New("平台要求补齐发布字段，原应用没有桌面默认能力，未擅自启用桌面功能")
	}
	if e = result("提交发布", r.ApiResp, r.Code); e != nil {
		return "", "", e
	}
	if r.Data == nil || value(r.Data.VersionId) == "" || value(r.Data.Version) == "" {
		return "", "", unknown
	}
	return *r.Data.VersionId, *r.Data.Version, nil
}

func run(ctx context.Context) error {
	if len(os.Args) != 7 {
		return identityError
	}
	domain := os.Args[6]
	if len(domain) > 197 || !regexp.MustCompile(`^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$`).MatchString(domain) {
		return identityError
	}
	action, slug, name, fp, target := os.Args[1], os.Args[2], os.Args[3], os.Args[4], os.Args[5]
	if !regexp.MustCompile(`^[a-z][a-z0-9-]{0,54}$`).MatchString(slug) || target != slug+"/"+action ||
		!slices.Contains([]string{"web-status", "web-authorize", "web-configure", "web-publish"}, action) {
		return identityError
	}
	var r receipt
	st, e := os.Lstat("runtime.json")
	if e != nil || !st.Mode().IsRegular() || st.Mode().Perm() != 0400 || st.Size() > 16384 {
		return identityError
	}
	b, e := os.ReadFile("runtime.json")
	if e != nil || json.Unmarshal(b, &r) != nil || !r.valid(fp) {
		return identityError
	}
	h := &http.Client{Timeout: 20 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	http.DefaultClient = h
	return client(r, slug, domain, name, h).execute(ctx, action, fp)
}
func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 12*time.Minute)
	defer cancel()
	if err := run(ctx); err != nil {
		fmt.Println("已暂停 ·", err)
		os.Exit(1)
	}
}
