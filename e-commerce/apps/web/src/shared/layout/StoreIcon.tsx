const shapes = {
  search: <><circle cx="10.8" cy="10.8" r="6" /><path d="m15 15 5 5" /></>,
  cart: <><path d="M2 3h3l3.2 12h10.2L21 6H6" /><circle cx="9" cy="20" r="1" /><circle cx="18" cy="20" r="1" /></>,
  person: <><circle cx="12" cy="8" r="3" /><path d="M5 19a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5H5Z" /></>,
  chevron: <path d="m9 6 6 6-6 6" />,
  tune: <path d="M3 6h8m4 0h6M11 3v6M3 12h3m4 0h11M6 9v6m-3 3h11m4 0h3m-7-3v6" />,
  check: <path d="m5 12 4 4L19 6" />,
  shield: <path d="M12 22s8-3.8 8-10V5l-8-3-8 3v7c0 6.2 8 10 8 10Zm-3-10 2 2 4-4" />,
  edit: <path d="M12 20H5v-5L16 4a2.1 2.1 0 0 1 3 3L8 18m6-12 4 4" />,
  pin: <><path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z" /><circle cx="12" cy="10" r="2.5" /></>,
  mail: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 6 9 7 9-7" /></>,
  key: <path d="M16 15a6 6 0 1 0-5.5-8.5L3 14v5h5v-3h3l2-2a6 6 0 0 0 3 1Zm1-5h.01" />,
  arrow: <path d="M4 12h15m-6-6 6 6-6 6" />,
  shoe: <path d="M3 9.5 7 4l3 2 1.5 4 3 3 4.2 1.5a3 3 0 0 1 2.3 3V20h-8L3 11V9.5Zm1 0L14 18h7M9.5 8.5 8 10m4.5 1.5L11 13" />,
  chair: <path d="M6 11V7a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v4M6 11a2 2 0 0 0-4 0v6a1 1 0 0 0 1 1h18a1 1 0 0 0 1-1v-6a2 2 0 0 0-4 0v3H6v-3Zm-2 7v2m16-2v2" />,
  watch: <><circle cx="12" cy="12" r="5" /><path d="m9 8 1-5h4l1 5m-6 8 1 5h4l1-5m-3-7v3l2 1" /></>,
  shirt: <path d="M8 4a4 4 0 0 0 8 0l5 3-2 4-3-1v10H8V10l-3 1-2-4 5-3Z" />,
  headphones: <path d="M3 14v-2a9 9 0 0 1 18 0v2M3 14a2 2 0 0 1 2-2h2v7H5a2 2 0 0 1-2-2v-3Zm18 0a2 2 0 0 0-2-2h-2v7h2a2 2 0 0 0 2-2v-3Z" />,
  leaf: <path d="M12 20C7 20 3 16 3 10a9 9 0 0 1 9 7 9 9 0 0 1 9-7c0 6-4 10-9 10Zm-3-8c0-3 1-6 3-8 2 2 3 5 3 8m-3 8v-3" />,
  book: <path d="M4 5h5a3 3 0 0 1 3 3v12a4 4 0 0 0-4-2H4V5Zm16 0h-5a3 3 0 0 0-3 3v12a4 4 0 0 1 4-2h4V5Z" />,
  grid: <path d="M4 4h6v6H4zm10 0h6v6h-6zM4 14h6v6H4zm10 0h6v6h-6z" />,
  heart: <path d="M12 20s-8.5-4.8-8.5-10.1a4.5 4.5 0 0 1 8.5-2 4.5 4.5 0 0 1 8.5 2C20.5 15.2 12 20 12 20Z" />,
  star: <path d="m12 3 2.8 5.8 6.4.9-4.6 4.5 1.1 6.4-5.7-3-5.7 3 1.1-6.4L2.8 9.7l6.4-.9L12 3Z" />,
  plus: <path d="M5 12h14m-7-7v14" />,
  minus: <path d="M5 12h14" />,
  store: <><path d="M3 10h18l-1.4-5H4.4L3 10Z" /><path d="M5 10v10h14V10M9 20v-6h6v6" /><path d="M3 10a2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0" /></>,
  wallet: <><rect x="3" y="6" width="18" height="14" rx="2" /><path d="M3 9h18M16 14h2" /><path d="M6 6V4h12v2" /></>,
  truck: <><path d="M3 6h11v11H3zM14 10h4l3 3v4h-7z" /><circle cx="7.5" cy="18" r="1.5" /><circle cx="17.5" cy="18" r="1.5" /></>,
}

export function StoreIcon({ name, className = 'size-6', filled = false }: { name: keyof typeof shapes; className?: string; filled?: boolean }) {
  return (
    <svg aria-hidden="true" className={`shrink-0 ${className}`} viewBox="0 0 24 24" fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      {shapes[name]}
    </svg>
  )
}
