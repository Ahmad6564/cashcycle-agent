/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: '#0b1020',
        surface: '#111833',
        panel: '#1a2244',
        muted: '#6d7a99',
        text: '#e8ecf4',
        accent: '#5b8dff',
        ok: '#34d399',
        warn: '#fbbf24',
        bad: '#f87171',
        border: '#2a3358',
      },
    },
  },
  plugins: [],
}
