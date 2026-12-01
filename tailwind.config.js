/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './layouts/**/*.html',
    './content/**/*.md',
    './assets/**/*.js',
  ],
  // 颜色 token 统一由 assets/css/main.css 的 :root 变量定义（黑金红 / 红涨绿跌），
  // 这里不再重复一套 slate/up/down/accent，避免两处色值漂移。
  theme: {
    extend: {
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
