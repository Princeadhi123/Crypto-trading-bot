/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  // The code puts these names together (`badge-${trade.status}`), so Tailwind does not find them
  safelist: ['badge-buy', 'badge-sell', 'badge-open', 'badge-closed'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#f0fdf4',
          100: '#dcfce7',
          400: '#4ade80',
          500: '#22c55e',
          600: '#16a34a',
          700: '#15803d',
        },
        dark: {
          900: '#0a0e1a',
          800: '#0f1629',
          700: '#141e35',
          600: '#1a2540',
          500: '#1e2d4a',
          400: '#243352',
        },
      },
    },
  },
  plugins: [],
}
