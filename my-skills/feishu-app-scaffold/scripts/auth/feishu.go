// Package auth implements Feishu (China) identity and permission checks.
// It has no global profile, application-registration fallback or browser storage.
package auth

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type App struct {
	ID     string `json:"app_id"`
	Secret string `json:"app_secret"`
}
type Person struct {
	App    string `json:"app_id"`
	Tenant string `json:"tenant_key"`
	Open   string `json:"open_id"`
}
type Token struct {
	Code    *int   `json:"code"`
	Value   string `json:"access_token"`
	Scope   string `json:"scope"`
	Seconds int    `json:"expires_in"`
}
type Scope struct {
	Name   string `json:"scope_name"`
	Type   string `json:"scope_type"`
	Status int    `json:"grant_status"`
}
type Inventory []Scope

var ErrProvider = errors.New("飞书请求未通过，未取得有效结果")

type Client struct {
	App       App
	Transport http.RoundTripper
}

func (c Client) call(ctx context.Context, path, bearer string, form url.Values, out any) error {
	method, endpoint := "GET", "https://open.feishu.cn/open-apis/"+path
	var body io.Reader
	if form != nil {
		method, endpoint = "POST", "https://accounts.feishu.cn/oauth/v3/token"
		form.Set("client_id", c.App.ID)
		form.Set("client_secret", c.App.Secret)
		body = strings.NewReader(form.Encode())
	}
	req, err := http.NewRequestWithContext(ctx, method, endpoint, body)
	if err != nil {
		return ErrProvider
	}
	if bearer != "" {
		req.Header.Set("Authorization", "Bearer "+bearer)
	}
	if form != nil {
		req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	}
	h := http.Client{Timeout: 12 * time.Second, Transport: c.Transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := h.Do(req)
	if err != nil {
		return ErrProvider
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 2<<20))
	var result struct{ Code *int }
	if err != nil || json.Unmarshal(raw, &result) != nil || result.Code == nil {
		return ErrProvider
	}
	if *result.Code != 0 {
		return fmt.Errorf("飞书业务码 %d", *result.Code)
	}
	if resp.StatusCode != 200 || json.Unmarshal(raw, out) != nil {
		return ErrProvider
	}
	return nil
}
func (c Client) token(ctx context.Context, form url.Values) (Token, error) {
	var tok Token
	if c.App.ID == "" || c.App.Secret == "" {
		return tok, ErrProvider
	}
	if err := c.call(ctx, "", "", form, &tok); err != nil {
		return Token{}, err
	}
	if tok.Value == "" || tok.Seconds <= 0 {
		return Token{}, ErrProvider
	}
	return tok, nil
}

// Identify exchanges only a Feishu in-client code. No browser PKCE verifier.
func (c Client) Identify(ctx context.Context, code string) (Person, Token, error) {
	if code == "" {
		return Person{}, Token{}, ErrProvider
	}
	tok, err := c.token(ctx, url.Values{"grant_type": {"authorization_code"}, "code": {code}})
	if err != nil {
		return Person{}, Token{}, err
	}
	var u struct{ Data Person }
	if err = c.call(ctx, "authen/v1/user_info", tok.Value, nil, &u); err != nil {
		return Person{}, Token{}, err
	}
	if u.Data.Open == "" || u.Data.Tenant == "" {
		return Person{}, Token{}, ErrProvider
	}
	u.Data.App = c.App.ID
	return u.Data, tok, nil
}
func (c Client) Inventory(ctx context.Context) (Inventory, error) {
	tok, err := c.token(ctx, url.Values{"grant_type": {"client_credentials"}})
	if err != nil {
		return nil, err
	}
	var r struct{ Data struct{ Scopes Inventory } }
	if err = c.call(ctx, "application/v6/scopes", tok.Value, nil, &r); err != nil {
		return nil, err
	}
	if r.Data.Scopes == nil {
		return nil, ErrProvider
	}
	return r.Data.Scopes, nil
}

type Capability struct{ Scope, Label string }

var Catalog = map[string]Capability{
	"doc-read":    {"docx:document:readonly", "读取新版文档正文"},
	"doc-write":   {"docx:document:write_only", "修改新版文档内容（不含读取）"},
	"wiki-spaces": {"wiki:space:retrieve", "列出可见知识空间"},
	"wiki-nodes":  {"wiki:node:retrieve", "在已知空间列出子节点（不含正文）"},
	"base-search": {"base:record:retrieve", "按条件查询多维表格记录"},
}

// Unknown or pending grants must be checked, never silently re-requested.
func (inv Inventory) Check(kind, scope string) string {
	if inv == nil || scope == "" || (kind != "tenant" && kind != "user") {
		return "unknown"
	}
	found := false
	for _, x := range inv {
		if x.Name == "" || (x.Type != "user" && x.Type != "tenant") {
			return "unknown"
		}
		if x.Type == kind && x.Name == scope {
			if x.Status != 1 || found {
				return "review"
			}
			found = true
		}
	}
	if found {
		return "granted"
	}
	return "missing"
}
