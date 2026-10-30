import { useState } from 'react'
import { useApiMutation } from '@poulidor/hub-socle'

/* Badges statut — tokens HUBCSS, zéro animation (perf/stabilité). */
const STATUS_STYLE = {
  pass: { background: 'var(--hub-color-success-soft)', color: 'var(--hub-color-success)' },
  fail: { background: 'var(--hub-color-danger-soft)', color: 'var(--hub-color-danger)' },
  warn: { background: 'var(--hub-color-primary-soft)', color: 'var(--hub-color-accent-strong)' },
}

const thStyle = {
  textAlign: 'left',
  padding: '8px 12px',
  borderBottom: '2px solid var(--hub-color-border)',
  fontSize: '0.85rem',
  color: 'var(--hub-color-muted)',
}

const tdStyle = {
  padding: '8px 12px',
  borderBottom: '1px solid var(--hub-color-border)',
  fontSize: '0.9rem',
}

function StatusBadge({ status }) {
  const style = STATUS_STYLE[status] || STATUS_STYLE.warn
  return (
    <span
      style={{
        ...style,
        padding: '2px 10px',
        borderRadius: 999,
        fontWeight: 600,
        fontSize: '0.8rem',
        textTransform: 'uppercase',
      }}
    >
      {status}
    </span>
  )
}

export default function ValidationPage() {
  const [report, setReport] = useState(null)
  const runValidation = useApiMutation({
    endpoint: '/api/validation/run?profile=safe',
    method: 'POST',
    invalidateKeys: [],
  })

  const run = () => {
    runValidation.mutate({}, { onSuccess: (data) => setReport(data) })
  }

  const summary = report?.summary
  const error = runValidation.error?.detail || runValidation.error?.message || null

  return (
    <section aria-label="Validation du socle Hub">
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, margin: '16px 0' }}>
        <button onClick={run} disabled={runValidation.isPending}>
          {runValidation.isPending ? 'Validation en cours…' : 'Lancer la validation'}
        </button>
        {summary && (
          <span style={{ color: 'var(--hub-color-muted)', fontSize: '0.9rem' }}>
            {summary.pass} pass · {summary.fail} fail · {summary.warn} warn ·{' '}
            {summary.duration_ms} ms
          </span>
        )}
      </div>

      {error && (
        <p role="alert" style={{ color: 'var(--hub-color-danger)' }}>
          {error}
        </p>
      )}

      {report && (
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <th style={thStyle}>Check</th>
              <th style={thStyle}>Statut</th>
              <th style={thStyle}>Sévérité</th>
              <th style={thStyle}>Durée</th>
              <th style={thStyle}>Détails</th>
            </tr>
          </thead>
          <tbody>
            {report.results.map((r) => (
              <tr key={r.check}>
                <td style={tdStyle}>{r.check}</td>
                <td style={tdStyle}>
                  <StatusBadge status={r.status} />
                </td>
                <td style={tdStyle}>{r.severity}</td>
                <td style={{ ...tdStyle, fontVariantNumeric: 'tabular-nums' }}>
                  {r.duration_ms} ms
                </td>
                <td
                  style={{
                    ...tdStyle,
                    fontFamily: 'var(--hub-font-mono)',
                    fontSize: '0.78rem',
                    wordBreak: 'break-all',
                  }}
                >
                  {JSON.stringify(r.details).slice(0, 90)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
