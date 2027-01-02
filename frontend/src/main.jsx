import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClientProvider } from '@tanstack/react-query'
import App from './App'
// Tout le socle est importé du paquet @poulidor/hub-socle (index.js exporte
// ErrorBoundary, ConfigProvider, AuthProvider, queryClient, LoginPrompt...).
import { ErrorBoundary } from '@poulidor/hub-socle'
import { ConfigProvider } from '@poulidor/hub-socle'
import { AuthProvider } from '@poulidor/hub-socle'
import { queryClient } from '@poulidor/hub-socle'
// Contrat CSS des composants socle (REFERENCE-APP-FINE.md §5.7) : les classes
// émises par les composants du paquet (header, message-*, login-prompt, btn…)
// ne sont PAS dans le build HUBCSS — sans cet import, Header / MessageBanner
// s'affichent sans style. Ordre : après les liens design-system de index.html,
// avant le CSS applicatif.
import '@poulidor/hub-socle/styles.css'
import './styles/index.css'

// Titre de l'onglet dès le premier rendu : APP_NAME du .env, passé à l'image par
// build arg (VITE_APP_NAME — cf. Dockerfile.frontend ; clé d'environnement en dev).
// Le <title> de index.html n'est plus qu'un défaut neutre (plus de nom d'app
// substitué au scaffold). Une fois la configuration chargée, le socle
// (ConfigContext) resynchronise document.title sur l'API.
document.title = import.meta.env.VITE_APP_NAME || document.title

// Arbre providers : ErrorBoundary > ConfigProvider > AuthProvider > QueryClientProvider
ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ErrorBoundary>
      <ConfigProvider>
        <AuthProvider>
          <QueryClientProvider client={queryClient}>
            <App />
          </QueryClientProvider>
        </AuthProvider>
      </ConfigProvider>
    </ErrorBoundary>
  </React.StrictMode>
)
