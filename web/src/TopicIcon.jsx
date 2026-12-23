import { useId } from 'react'

export function TopicIcon({ kind = 'document' }) {
  const id = useId()
  return (
    <svg viewBox="0 0 48 48" fill="none" stroke="none" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" focusable="false"
      style={{ display: 'block', width: '100%', height: '100%' }}>
      <defs>
        <linearGradient id={`${id}-alloy`} x1=".18" y1=".04" x2=".8" y2="1">
          <stop stopColor="#fff" />
          <stop offset=".42" stopColor="#e2e2e4" />
          <stop offset="1" stopColor="#a3a3a6" />
        </linearGradient>
        <linearGradient id={`${id}-edge`} x1=".05" y1=".15" x2=".94" y2=".9">
          <stop stopColor="#8c8c8f" />
          <stop offset=".22" stopColor="#f4f4f5" />
          <stop offset=".4" stopColor="#aaaab0" />
          <stop offset=".7" stopColor="#525255" />
          <stop offset=".88" stopColor="#9c9c9e" />
          <stop offset="1" stopColor="#4d4d50" />
        </linearGradient>
        <linearGradient id={`${id}-ink`} x1=".4" y1="0" x2=".8" y2="1">
          <stop stopColor="#37373b" />
          <stop offset="1" stopColor="#7f7f83" />
        </linearGradient>
        {(kind === 'books' || kind === 'box') && (
          <linearGradient id={`${id}-pages`} x1="0" y1=".4" x2="1" y2=".52">
            <stop stopColor="#949497" />
            <stop offset=".12" stopColor="#fff" />
            <stop offset=".73" stopColor="#c7c7ca" />
            <stop offset="1" stopColor="#98989b" />
          </linearGradient>
        )}
      </defs>
      <TopicShape kind={kind} id={id} />
    </svg>
  )
}

function TopicShape({ kind, id }) {
  const alloy = `url(#${id}-alloy)`
  const edge = `url(#${id}-edge)`
  const ink = `url(#${id}-ink)`
  const pages = `url(#${id}-pages)`

  switch (kind) {
    case 'tray':
      return (
        <g strokeLinejoin="round">
          <path fill={edge} stroke="#858589" d="M5 26 12 14a4 4 0 0 1 3.5-2H33a4 4 0 0 1 3.5 2L43 26v11q0 5-5 5H9q-5 0-5-5v-7q0-2 1-4Z" />
          <path fill={ink} stroke="#a7a7a9" d="M7 27 14 15h20l7 12-6 9H12Z" />
          <path fill={alloy} stroke="#f3f3f4" strokeWidth=".8" d="M5 27h10q1.8 0 2.5 2.5C18.8 35 29 35 30.5 29.5Q31.2 27 33 27h9v9q0 4-4 4H9q-4 0-4-4Z" />
          <path stroke="#4c4c50" strokeLinecap="round" strokeWidth="6.7" d="M24.7 6v17m-6.9-6.4 6.9 6.9 6.9-6.9" />
          <path stroke={alloy} strokeLinecap="round" strokeWidth="6" d="M23.4 5v16.6M16.5 15l6.9 6.9 6.9-6.9" />
        </g>
      )
    case 'clock':
      return (
        <>
          <ellipse cx="25.5" cy="24.5" rx="19.6" ry="21" fill={edge} stroke="#76767a" strokeWidth=".7" />
          <ellipse cx="22" cy="24" rx="18.9" ry="20.6" fill={alloy} stroke="#aaaab0" strokeWidth=".7" />
          <ellipse cx="22" cy="24" rx="16" ry="17.6" fill={ink} stroke="#fff" strokeWidth=".8" />
          <ellipse cx="22" cy="24.7" rx="15.7" ry="17" fill={alloy} />
          <path stroke="#868689" strokeWidth="1.6" strokeLinecap="round" d="M22 9v2M22 37v2M8.5 24h2m23 0h2" />
          <path stroke={ink} strokeLinecap="round" strokeWidth="3.2" d="M22 14v10l7.4 4.4" />
          <circle cx="22" cy="24" r="2" fill="#555557" />
        </>
      )
    case 'books':
      return (
        <>
          <defs>
            <g id={`${id}-volume`}>
              <path fill={edge} stroke="#67676b" strokeWidth=".8" d="M3 15 24 7l20 7v8l-22 8L5 24Q1 22 3 15Z" />
              <path fill={pages} d="m22 22 21-7a7 7 0 0 0 0 6l-21 7Z" />
              <path fill={alloy} stroke="#dcdcdf" strokeWidth=".6" d="m4 14 21-8 19 7.5L22 21Z" />
              <path fill={ink} d="m4 14 18 7q-2 5 0 9L5 24q-4-1.5-1-10" />
              <path stroke="#d8d8db" strokeWidth="1.4" d="M7 18.5 16 22" />
            </g>
          </defs>
          <use href={`#${id}-volume`} y="14" />
          <use href={`#${id}-volume`} x="2" y="6" />
          <use href={`#${id}-volume`} y="-2" />
        </>
      )
    case 'box':
      return (
        <>
          <path fill={edge} stroke="#79797d" strokeLinejoin="round" strokeWidth="2" d="m4 13 20-9 20 9v22l-20 9-20-9Z" />
          <path fill={alloy} d="M4 13 24 4l20 9-20 9Z" />
          <path fill={pages} d="m4 13 20 9v22L4 35Z" />
          <path fill={ink} d="m44 13-20 9v22l20-9Z" />
          <path fill="#a3a3a6" d="m11 10 6-3 20 9v10l-6 3V19Z" />
          <path stroke="#777" strokeWidth="2" d="m8 31 8 3" />
        </>
      )
    case 'card':
      return (
        <g transform="rotate(-10 24 24)">
          <rect x="3" y="11" width="43" height="30" rx="5" fill={edge} stroke="#818184" />
          <rect x="2" y="9" width="42" height="29" rx="5" fill={alloy} stroke="#b4b4b6" />
          <circle cx="14" cy="20" r="4" fill="#606064" />
          <path fill="#606064" d="M7.5 31a6.5 6.5 0 0 1 13 0Z" />
          <path stroke="#77777b" strokeLinecap="round" strokeWidth="2.7" d="M25 20h12m-12 6h8" />
        </g>
      )
    default:
      return (
        <g transform="rotate(-7 24 24)" strokeLinejoin="round">
          <path fill={edge} stroke="#79797d" d="M14 6h17l10 10v24q0 5-5 5H14q-5 0-5-5V11q0-5 5-5Z" />
          <path fill={alloy} stroke="#b4b4b6" strokeWidth=".8" d="M12 3h16l10 10v25q0 4-4 4H12q-4 0-4-4V7q0-4 4-4Z" />
          <path fill={edge} d="M28 3v7q0 3 3 3h7Z" />
          <path stroke={ink} strokeLinecap="round" strokeWidth="2.5" d="M15 20h16m-16 6h16m-16 6h10" />
        </g>
      )
  }
}
