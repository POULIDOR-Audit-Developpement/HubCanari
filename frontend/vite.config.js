// SPDX-License-Identifier: MIT
// Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

import { existsSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// Point d'extension app : frontend/vite.app.js (absent du gabarit, possédé par
// l'app) exporte par défaut des plugins Vite supplémentaires (ex. tailwindcss()).
// Même philosophie que app.mk / docker-compose.override.yml : la copie reste
// pure, l'app étend sans dériver.
// Résolu depuis process.cwd() (npm scripts s'exécutent dans frontend/) et non
// depuis import.meta.url ni un specifier littéral : Vite bundle ce fichier via
// esbuild dans node_modules/.vite-temp/ — un import('./vite.app.js') littéral y
// échouerait à la résolution statique (fichier absent du gabarit) et
// import.meta.url y pointerait vers le bundle temporaire.
const appConfigPath = `${process.cwd()}/vite.app.js`
let appPlugins = []
if (existsSync(appConfigPath)) {
  appPlugins = (await import(pathToFileURL(appConfigPath).href)).default
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')

  return {
    plugins: [react(), ...appPlugins],
    resolve: {
      // La dep @poulidor/hub-socle est un lien file: (symlink node_modules ->
      // HUBsocle) : préserver le chemin à travers le symlink pour que les
      // peer deps du socle (react, lucide-react, @tanstack/react-query) se
      // résolvent depuis les node_modules de l'app hôte.
      preserveSymlinks: true,
    },
    optimizeDeps: {
      esbuildOptions: {
        loader: { '.jsx': 'jsx' },
      },
    },
    server: {
      host: '0.0.0.0',
      port: 3000,
      proxy: {
        '/api': {
          target: 'http://api:8000',
          changeOrigin: true,
        },
        '/hub': {
          target: `http://${env.HUB_HOST || 'localhost'}:${env.HUB_API_PORT || '8000'}`,
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/hub/, ''),
        },
      },
    },
    build: {
      outDir: 'dist',
      sourcemap: false,
    },
  }
})
