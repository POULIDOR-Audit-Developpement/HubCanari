import { useEffect, useState } from 'react'
import { useAuth, useConfig, useApiQuery, useApiMutation } from '@poulidor/hub-socle'
import { LoginPrompt } from '@poulidor/hub-socle'
import { MessageBanner, MessageArchive } from '@poulidor/hub-socle'
import Header from '@poulidor/hub-socle/components/Header.jsx'
import ValidationPage from './pages/ValidationPage.jsx'

function App() {
  const config = useConfig()
  const { isAuthenticated } = useAuth()
  const [name, setName] = useState('')
  const [tab, setTab] = useState('items')
  const [theme, setTheme] = useState(() => localStorage.getItem('theme') || 'light')

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('theme', theme)
  }, [theme])

  const toggleTheme = () => setTheme(prev => prev === 'dark' ? 'light' : 'dark')

  // Lecture authentifiée : Bearer injecté automatiquement, no-op si non connecté
  // (auth: true → requête désactivée sans token), refresh auto sur 401.
  const itemsQuery = useApiQuery({ queryKey: ['items'], endpoint: '/api/items', auth: true })
  const items = itemsQuery.data || []

  // Mutations authentifiées (Bearer auto) + invalidation du cache ['items'].
  const addItem = useApiMutation({ endpoint: '/api/items', method: 'POST', invalidateKeys: [['items']] })
  const removeItem = useApiMutation({
    endpoint: ({ id }) => `/api/items/${id}`,
    method: 'DELETE',
    invalidateKeys: [['items']],
  })

  // Erreurs toujours affichables : detail (string OU tableau 422) / message / String
  // (évite le rendu « [object Object] » quand detail est un objet de validation).
  const formatError = (err) => {
    if (!err) return null
    return err.detail || err.message || String(err)
  }
  const error = formatError(itemsQuery.error) || formatError(addItem.error) || formatError(removeItem.error)

  if (!config.loaded) {
    return (
      <div className="loading">
        <p>Chargement de la configuration...</p>
      </div>
    )
  }

  const submitAdd = (e) => {
    e.preventDefault()
    addItem.mutate({ name }, { onSuccess: () => setName('') })
  }

  return (
    <div className="hub-shell">
      <Header theme={theme} toggleTheme={toggleTheme} />
      <main className="hub-container">
        <div style={{ maxWidth: 720, margin: '0 auto', padding: 24 }}>
          {!isAuthenticated ? (
            <LoginPrompt />
          ) : (
            <>
              <h1>Canary Socle</h1>
              <nav style={{ display: 'flex', gap: 8, marginBottom: 16 }} aria-label="Navigation">
                <button
                  onClick={() => setTab('items')}
                  aria-pressed={tab === 'items'}
                  style={tab === 'items'
                    ? { fontWeight: 700, borderBottom: '2px solid var(--hub-color-primary)' }
                    : {}}
                >
                  Items
                </button>
                <button
                  onClick={() => setTab('validation')}
                  aria-pressed={tab === 'validation'}
                  style={tab === 'validation'
                    ? { fontWeight: 700, borderBottom: '2px solid var(--hub-color-primary)' }
                    : {}}
                >
                  Validation socle
                </button>
              </nav>
              {tab === 'validation' ? (
                <ValidationPage />
              ) : (
                <>
                  <form onSubmit={submitAdd} style={{ display: 'flex', gap: 8, margin: '16px 0' }}>
                    <input
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Nouvel item"
                      style={{ flex: 1, padding: 8 }}
                    />
                    <button type="submit" disabled={addItem.isPending}>Ajouter</button>
                  </form>
                  {error && <p role="alert">{error}</p>}
                  {itemsQuery.isLoading && <p>Chargement...</p>}
                  <ul style={{ listStyle: 'none', padding: 0 }}>
                    {items.map((i) => (
                      <li key={i.id} style={{ display: 'flex', justifyContent: 'space-between', padding: 8, borderBottom: '1px solid #e2e8f0' }}>
                        <span>{i.name}</span>
                        <button onClick={() => removeItem.mutate({ id: i.id })}>Supprimer</button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
        </div>
      </main>
      {/* Messagerie Hub (SSE) — flottants, null si non authentifié */}
      <MessageBanner />
      <MessageArchive />
    </div>
  )
}

export default App
