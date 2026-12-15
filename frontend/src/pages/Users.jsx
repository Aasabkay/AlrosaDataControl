import { useState } from 'react'

import { api } from '../api'
import { Loading, ErrorNote, Panel } from '../components/ui'
import { useApi } from '../hooks/useApi'

const ROLES = [
  { value: 'user', label: 'Пользователь' },
  { value: 'admin', label: 'Администратор' },
]

function UserRow({ user, onChanged }) {
  const [role, setRole] = useState(user.role)
  const [active, setActive] = useState(user.is_active)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)
  const [error, setError] = useState(null)

  async function saveAccess() {
    setBusy(true)
    setError(null)
    setMessage(null)
    try {
      await api.patch(`/users/${user.id}`, { role, is_active: active })
      setMessage('Сохранено')
      onChanged()
    } catch (saveError) {
      setError(saveError.message)
    } finally {
      setBusy(false)
    }
  }

  async function resetPassword() {
    setBusy(true)
    setError(null)
    setMessage(null)
    try {
      await api.post(`/users/${user.id}/password`, { password })
      setPassword('')
      setMessage('Пароль сброшен')
    } catch (saveError) {
      setError(saveError.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <tr>
      <td>{user.id}</td>
      <td>{user.login}</td>
      <td>
        <select value={role} onChange={(event) => setRole(event.target.value)}>
          {ROLES.map((item) => (
            <option key={item.value} value={item.value}>{item.label}</option>
          ))}
        </select>
      </td>
      <td>
        <label className="inline-check">
          <input
            type="checkbox"
            checked={active}
            onChange={(event) => setActive(event.target.checked)}
          />
          активен
        </label>
      </td>
      <td>
        <div className="controls">
          <button className="button-like" type="button" disabled={busy}
                  onClick={saveAccess}>
            Сохранить
          </button>
          <input
            type="password"
            value={password}
            placeholder="Новый пароль"
            autoComplete="new-password"
            onChange={(event) => setPassword(event.target.value)}
          />
          <button className="button-like secondary" type="button" disabled={busy || password.length < 8}
                  onClick={resetPassword}>
            Сбросить пароль
          </button>
        </div>
        {message && <span className="muted">{message}</span>}
        {error && <ErrorNote message={error} />}
      </td>
    </tr>
  )
}

export default function Users() {
  const { data: users, loading, error, reload } = useApi('/users/')
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState('user')
  const [createError, setCreateError] = useState(null)
  const [created, setCreated] = useState(null)

  async function createUser(event) {
    event.preventDefault()
    setCreateError(null)
    setCreated(null)
    try {
      const user = await api.post('/users/', { login, password, role })
      setCreated(user)
      setLogin('')
      setPassword('')
      setRole('user')
      reload()
    } catch (createFailure) {
      setCreateError(createFailure.message)
    }
  }

  if (loading) return <Loading />
  if (error) return <ErrorNote message={error} />

  return (
    <>
      <Panel title="Новый пользователь">
        <form className="meta-form" onSubmit={createUser}>
          <label>
            Логин
            <input type="text" value={login} required
                   onChange={(event) => setLogin(event.target.value)} />
          </label>
          <label>
            Пароль (не короче 8 символов)
            <input type="password" value={password} required minLength={8}
                   autoComplete="new-password"
                   onChange={(event) => setPassword(event.target.value)} />
          </label>
          <label>
            Роль
            <select value={role} onChange={(event) => setRole(event.target.value)}>
              {ROLES.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
          </label>
          <button className="button-like" type="submit">Создать</button>
        </form>
        {created && <p className="muted">Пользователь {created.login} создан.</p>}
        {createError && <ErrorNote message={createError} />}
      </Panel>

      <Panel title="Пользователи">
        <table className="data">
          <thead>
            <tr>
              <th>ID</th>
              <th>Логин</th>
              <th>Роль</th>
              <th>Доступ</th>
              <th>Действия</th>
            </tr>
          </thead>
          <tbody>
            {Array.isArray(users) && users.map((user) => (
              <UserRow key={user.id} user={user} onChanged={reload} />
            ))}
          </tbody>
        </table>
      </Panel>
    </>
  )
}
