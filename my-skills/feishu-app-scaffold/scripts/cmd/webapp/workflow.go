package main

import (
	"bytes"
	"compress/gzip"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"reflect"
	"slices"
	"strings"
	"time"

	"github.com/larksuite/oapi-sdk-go/v3/scene/registration"
	qr "github.com/skip2/go-qrcode"
)

// Accept only the exact increments for the app in the registration receipt.
func validQR(raw, id string, scopes []string) bool {
	u, e := url.Parse(raw)
	if e != nil || u.Scheme != "https" || u.User != nil || u.Fragment != "" || (u.Host != "open.feishu.cn" && u.Host != "accounts.feishu.cn") {
		return false
	}
	q, e := url.ParseQuery(u.RawQuery)
	if e != nil || q.Get("clientID") != id || q.Has("createOnly") {
		return false
	}
	for k, v := range q {
		if len(v) != 1 {
			return false
		}
		switch strings.ToLower(k) {
		case "clientid":
			if k != "clientID" {
				return false
			}
		case "appid", "app_id", "client_id", "scope", "scopes", "callback", "redirect_uri", "preset", "name", "createonly":
			return false
		}
	}
	b, e := base64.RawURLEncoding.DecodeString(q.Get("addons"))
	if e != nil {
		return false
	}
	gz, e := gzip.NewReader(bytes.NewReader(b))
	if e != nil {
		return false
	}
	defer gz.Close()
	payload, e := io.ReadAll(io.LimitReader(gz, 4096))
	var got, want any
	expected, _ := json.Marshal(map[string]any{"preset": false, "scopes": map[string]any{"tenant": scopes}})
	return e == nil && len(payload) < 4096 && json.Unmarshal(payload, &got) == nil && json.Unmarshal(expected, &want) == nil && reflect.DeepEqual(got, want)
}

type registrar func(context.Context, *registration.Options) (*registration.RegisterAppResult, error)

func (o *operator) authorize(ctx context.Context, missing []string, register registrar) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	shown := false
	opts := &registration.Options{AppID: o.id, CreateOnly: false, Domain: "https://accounts.feishu.cn", LarkDomain: "https://accounts.feishu.cn",
		Addons: &registration.AppAddons{Preset: ptr(false), Scopes: registration.AppAddonsScopes{Tenant: missing}}}
	opts.OnStatusChange = func(s *registration.StatusChangeInfo) {
		if s == nil || s.Status == registration.StatusDomainSwitched {
			cancel()
		}
	}
	opts.OnQRCode = func(q *registration.QRCodeInfo) {
		if shown || q == nil || q.ExpireIn <= 0 || !validQR(q.URL, o.id, missing) {
			cancel()
			return
		}
		png, e := qr.Encode(q.URL, qr.Medium, 640)
		if e != nil {
			cancel()
			return
		}
		shown = true
		// Private machine channel only. The local wrapper displays the temporary file, never the URL.
		fmt.Printf("QR %d %s\n", q.ExpireIn, base64.StdEncoding.EncodeToString(png))
	}
	result, e := register(ctx, opts)
	if e != nil || ctx.Err() != nil || !shown || result == nil || result.ClientID != o.id {
		return errors.New("授权回执未确认，不重扫、不改写原凭据")
	}
	result.ClientSecret = ""
	left, e := o.missing(ctx)
	if e != nil {
		return e
	}
	if len(left) > 0 {
		return errors.New("管理权限尚未生效，等待授权或审批，不重复出码")
	}
	fmt.Println("已完成 · 已用原应用凭据核实管理权限")
	return nil
}

type receiptState struct {
	Fingerprint                 string
	Online, Draft, Desktop      string
	Attempted                   bool
	Submitted, SubmittedVersion string
	FixAttempted                bool
	Fixed, FixedVersion         string
}

const marker = "web-init.json"

func load(fp string) (*receiptState, error) {
	info, e := os.Lstat(marker)
	if os.IsNotExist(e) {
		return nil, nil
	}
	if e != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 {
		return nil, identityError
	}
	data, e := os.ReadFile(marker)
	var m receiptState
	if e != nil || json.Unmarshal(data, &m) != nil || m.Fingerprint != fp {
		return nil, identityError
	}
	return &m, nil
}
func (m *receiptState) save() error {
	b, e := json.Marshal(m)
	if e != nil {
		return unknown
	}
	f, e := os.CreateTemp(".", "web-init-*")
	if e != nil {
		return unknown
	}
	defer os.Remove(f.Name())
	_, e = f.Write(b)
	if e == nil {
		e = f.Sync()
	}
	if closeErr := f.Close(); e != nil || closeErr != nil || os.Rename(f.Name(), marker) != nil {
		return unknown
	}
	return nil
}

func (o *operator) execute(ctx context.Context, action, fp string) error {
	fmt.Println("进行中 · 检查原应用管理权限")
	missing, e := o.missing(ctx)
	if e != nil {
		return e
	}
	if !slices.Contains(missing, selfScope) && slices.Contains(missing, patchScope) {
		// A matching live app needs no additional write permission.
		s, err := o.inspect(ctx)
		if err != nil {
			return err
		}
		m, err := load(fp)
		if err != nil {
			return err
		}
		if m != nil && m.Attempted && action != "web-authorize" {
			return o.checkSubmission(ctx, s, m, false)
		}
		if s.ready() && s.visible {
			fmt.Println("已核实 · 当前线上配置匹配，无需新增修改权限")
			if action == "web-authorize" {
				return nil
			}
			return reportReady(s)
		}
		if s.draft != "" {
			return errors.New("已有待发布草稿，先核实来源，不新增修改权限")
		}
	}
	if len(missing) > 0 {
		fmt.Println("缺少管理权限 ·", strings.Join(missing, "、"))
		if action == "web-status" {
			return nil
		}
		if action != "web-authorize" {
			return errors.New("仅处理缺少的管理授权，暂不写入配置")
		}
		return o.authorize(ctx, missing, registration.RegisterApp)
	}
	fmt.Println("已完成 · 管理权限已生效")
	if action == "web-authorize" {
		return nil
	}
	s, e := o.inspect(ctx)
	if e != nil {
		return e
	}
	m, e := load(fp)
	if e != nil {
		return e
	}
	if m != nil && m.Attempted {
		return o.checkSubmission(ctx, s, m, action == "web-publish")
	}
	if m != nil && s.pc != m.Desktop {
		return errors.New("桌面能力已变化，暂停核对")
	}
	if s.ready() && s.visible {
		return reportReady(s)
	}
	if action == "web-status" {
		fmt.Printf("检查完成 · 主页匹配=%t 重定向匹配=%t 移动默认网页=%t 仅创建者建议=%t，暂不手机验收\n", s.home, s.redirect, s.mobile, s.visible)
		return nil
	}
	if m == nil {
		if s.draft != "" {
			return errors.New("已有未识别的待发布草稿，不能连带提交")
		}
		if s.ready() && !s.visible {
			return errors.New("手机入口已是网页，先核实可见建议，不重复发布")
		}
		if e = o.configure(ctx, s); e != nil {
			return e
		}
		after, e := o.inspect(ctx)
		if e != nil {
			return e
		}
		if !after.redirect || after.online != s.online || after.pc != s.pc {
			return errors.New("重定向未生效或版本、桌面能力发生变化，停止提交")
		}
		m = &receiptState{Fingerprint: fp, Online: s.online, Draft: after.draft, Desktop: s.pc}
		if e = m.save(); e != nil {
			return e
		}
		s = after
	}
	if !s.redirect || m.Online != s.online || m.Draft != s.draft || m.Desktop != s.pc {
		return errors.New("配置后的版本或桌面能力已变化，停止提交")
	}
	if s.ready() && s.visible {
		return reportReady(s)
	}
	if action == "web-configure" {
		fmt.Println("已完成 · 网页配置已提交，重定向已回读")
		return nil
	}
	if action != "web-publish" {
		return identityError
	}
	fmt.Println("进行中 · 提交移动网页版本并回读工作台默认入口")
	m.Attempted = true
	if e = m.save(); e != nil {
		return e
	}
	number := s.next
	if s.draft != "" {
		number = ""
	}
	id, version, e := o.publish(ctx, s.pc, number)
	if e != nil {
		return e
	}
	m.Submitted, m.SubmittedVersion = id, version
	if e = m.save(); e != nil {
		return e
	}
	fmt.Println("已完成 · 已受理首次提交，正在核对线上版本")
	live, e := o.waitRelease(ctx, m)
	if e != nil {
		return e
	}
	return o.checkSubmission(ctx, live, m, true)
}

// Only poll after a successful submission with a saved receipt. No writes or
// resubmissions in this loop. A standalone web-status is always a single read.
func (o *operator) waitRelease(parent context.Context, m *receiptState) (snapshot, error) {
	id, previous := m.Submitted, m.Online
	if m.FixAttempted {
		id, previous = m.Fixed, m.Submitted
	}
	if id == "" || id == previous {
		return snapshot{}, unknown
	}
	ctx, cancel := context.WithTimeout(parent, time.Minute)
	defer cancel()
	sawBot := false
	for i := 0; ; i++ {
		s, err := o.inspectRelease(ctx, id)
		if err == nil {
			if s.pc != m.Desktop || (s.draft != "" && s.draft != m.Draft) {
				return s, errors.New("等待期间桌面能力或草稿发生变化，停止发布")
			}
			switch s.online {
			case previous:
				err = syncing
			case id:
				// Count only reads of this specific version. Let a correction propagate
				// until the deadline: it must never trigger a second correction.
				if s.enabled && (!s.bot || (sawBot && !m.FixAttempted) || i == len(o.pollDelays)) {
					return s, nil
				}
				sawBot = s.enabled && s.bot
				err = syncing
			default:
				return s, errors.New("出现其他线上版本，停止等待")
			}
		}
		if (err != syncing && err != reviewing) || i == len(o.pollDelays) {
			return s, err
		}
		state := "同步"
		if err == reviewing {
			state = "审核"
		}
		delay := o.pollDelays[i]
		fmt.Printf("进行中 · 等待飞书%s，%s 后只读复查（%d/%d）\n", state, delay, i+1, len(o.pollDelays))
		select {
		case <-ctx.Done():
			return s, err
		case <-time.After(delay):
		}
	}
}

func reportReady(s snapshot) error {
	fmt.Printf("已核实 · %s 手机工作台默认网页、主页和重定向均匹配\n", s.version)
	fmt.Println("WEB_READY")
	return nil
}

// A first release can consume a draft that retained bot as the mobile default.
// Only an approved publish operation may correct this specific observed state.
func (o *operator) checkSubmission(ctx context.Context, s snapshot, m *receiptState, allowFix bool) error {
	id, version := m.Submitted, m.SubmittedVersion
	if m.FixAttempted {
		id, version = m.Fixed, m.FixedVersion
	}
	if id == "" || version == "" || s.online != id || s.version != version || !s.enabled {
		return errors.New("回执与线上版本尚未核对一致，仅查询状态，不重复提交")
	}
	if s.pc != m.Desktop || !s.home || !s.redirect || !s.clean || s.draft != "" {
		return errors.New("桌面能力、网址、权限或版本状态不符合预期，禁止继续发布")
	}
	// The correction carries no visibility edits. Its predecessor had the owner-only list.
	if !s.visible && !(m.FixAttempted && m.Submitted != "" && s.visibilityOmitted) {
		return errors.New("可见性建议尚未核实，停止提交")
	}
	if s.mobile {
		if m.FixAttempted && !s.note {
			return errors.New("修正版更新说明与请求不一致，先核对版本")
		}
		if !s.visible {
			fmt.Println("线上核对 · 修正版未提交新名单，沿用前一版仅创建者的建议，最终范围未独立核实")
		}
		return reportReady(s)
	}
	if !s.bot || m.FixAttempted || s.pc == "" {
		return errors.New("手机默认入口仍未核实为网页，停止继续发布，暂不手机验收")
	}
	if !allowFix {
		fmt.Println("检查完成 · 网页已上线但手机默认仍为机器人，需在原发布授权内单独修正一次")
		return nil
	}
	// Recheck the immutable version and all preconditions after propagation, before writing.
	missing, e := o.missing(ctx)
	if e != nil {
		return e
	}
	if len(missing) != 0 {
		return errors.New("权限已变化，取消入口修正")
	}
	again, e := o.inspect(ctx)
	if e != nil {
		return e
	}
	if again != s {
		return o.checkSubmission(ctx, again, m, false)
	}
	fmt.Printf("进行中 · %s 仍默认打开机器人，只提交 %s 修正手机入口\n", s.version, s.next)
	m.FixAttempted = true
	if e = m.save(); e != nil {
		return e
	}
	id, version, e = o.publish(ctx, m.Desktop, s.next)
	if e != nil {
		return e
	}
	if version != s.next || id == m.Submitted {
		return errors.New("入口修正版回执异常，禁止继续提交")
	}
	m.Fixed, m.FixedVersion = id, version
	if e = m.save(); e != nil {
		return e
	}
	fmt.Println("已完成 · 修正请求已受理，正在核对手机默认入口")
	final, e := o.waitRelease(ctx, m)
	if e != nil {
		return e
	}
	return o.checkSubmission(ctx, final, m, false)
}
