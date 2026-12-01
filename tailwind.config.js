/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './layouts/**/*.html',
    './content/**/*.md',
    './assets/**/*.js',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        slate: {
          950: '#0b1120',
          900: '#0f172a',
          850: '#16213a',
          800: '#1e293b',
          700: '#334155',
        },
        // 金融数据色：红涨绿跌（A 股习惯）
        up: '#b00a1d',
        down: '#036639',
        accent: '#90145f',
      },
      fontFamily: {
        sans: ['"Noto Sans SC"', '"Segoe UI"', 'system-ui', '"PingFang SC"', '"Microsoft YaHei"', 'sans-serif'],
        serif: ['"Noto Serif SC"', '"Source Han Serif SC"', '"Songti SC"', 'SimSun', 'Georgia', 'serif'],
        mono: ['"Cascadia Mono"', 'Consolas', '"SF Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [
    require('@tailwindcss/typography'),
  ],
  safelist: [
    'trend-up',
    'trend-down',
    'card',
    'nav-link',
    'nav-link-active',
    'num',
  ],
}
