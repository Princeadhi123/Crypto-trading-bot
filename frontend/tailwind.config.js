/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  // Trades.jsx puts these names together (`badge-${trade.status}`), so Tailwind does not find them
  safelist: ['badge-open', 'badge-closed'],
  theme: {
    extend: {
      colors: { muted: 'var(--text-muted)' },
    },
  },
  plugins: [],
}
