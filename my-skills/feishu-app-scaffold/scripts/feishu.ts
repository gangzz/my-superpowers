// Vue 3 入口可直接导入。应用先自行加载官方飞书 H5 SDK。
type Challenge = { appID: string; scopeList: string[]; state: string }
type Bridge = Window & {
  h5sdk?: {ready: (fn: () => void) => void}
  tt?: {requestAccess?: (options: Challenge & {
    success: (reply: {code: string; state: string}) => void
    fail: () => void
  }) => void}
}
async function post<T>(path: string, body: object = {}): Promise<T> {
  const res = await fetch('/auth/' + path, {
    method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: {'Content-Type': 'application/json', 'X-Feishu-App': '1'},
    body: JSON.stringify(body), redirect: 'error'
  })
  if (!res.ok) throw new Error('飞书会话或授权未通过，HTTP ' + res.status)
  return res.json() as Promise<T>
}
export type Person = { app_id: string; tenant_key: string; open_id: string }
let busy = false
async function authorize<T>(cap?: string): Promise<T> {
  if (busy) throw new Error('正在确认身份，请等待')
  busy = true
  try {
    const ch = await post<Challenge>(cap ? 'start?cap=' + encodeURIComponent(cap) : 'start')
    const bridge = window as Bridge
    const code = await new Promise<string>((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('飞书未响应，请重新打开应用')), 150000)
      const fail = () => { clearTimeout(timer); reject(new Error('请从飞书打开并确认授权，未自动重试')) }
      if (!bridge.h5sdk?.ready) return fail()
      bridge.h5sdk.ready(() => {
        if (!bridge.tt?.requestAccess) return fail()
        bridge.tt.requestAccess({...ch, fail, success(reply) {
          if (!reply.code || reply.state !== ch.state) return fail()
          clearTimeout(timer)
          resolve(reply.code)
        }})
      })
    })
    return await post<T>('finish', {state: ch.state, code})
  } finally { busy = false }
}
export const enterFeishu = () => authorize<Person>()
export const checkAccess = (cap: string) => authorize<{verified: string}>(cap)
export const me = () => post<Person>('me')
export const logout = () => post<{ok: boolean}>('logout')
