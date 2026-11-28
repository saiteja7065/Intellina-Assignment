// Small fetch wrapper: adds the logged-in user's ID and turns API errors into exceptions.
export async function api(path, { method = 'GET', body, form } = {}) {
  const user = JSON.parse(localStorage.getItem('user') || 'null')
  const headers = {}
  if (user) headers['X-User-Id'] = String(user.user_id)

  let payload
  if (form) {
    payload = form // FormData: browser sets the multipart Content-Type
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }

  const res = await fetch(`/api${path}`, { method, headers, body: payload })
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const detail = data?.detail
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${res.status})`)
  }
  return data
}
