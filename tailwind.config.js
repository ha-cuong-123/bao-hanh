/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./app/templates/**/*.html", "./app/static/**/*.js"],
  theme: {
    extend: {
      colors: {
        ink: "#1e1a16",
        muted: "#6d655c",
        line: "#e4dcd0",
        paper: "#f3efe7",
        card: "#fffdf9",
        green: {
          DEFAULT: "#1f7a4d",
          ink: "#145c38",
          soft: "#e5f4ec",
        },
        danger: {
          DEFAULT: "#9b2c2c",
          soft: "#fde8e8",
        },
        warn: {
          DEFAULT: "#8a5a00",
          soft: "#fff4d6",
        },
        info: {
          DEFAULT: "#1d4e89",
          soft: "#e7f0fb",
        },
        forest: "#1c2822",
      },
      fontFamily: {
        sans: ['"Segoe UI"', "ui-sans-serif", "system-ui", "sans-serif"],
      },
      maxWidth: {
        customer: "45rem",
        admin: "80rem",
      },
      boxShadow: {
        thumb: "0 8px 24px rgba(40, 36, 28, 0.28)",
      },
    },
  },
  plugins: [],
  safelist: [
    "badge",
    "badge-con_han",
    "badge-het_han",
    "badge-huy",
    "badge-cho_gui",
    "badge-da_gui",
    "badge-da_nhan",
    "badge-dang_sua",
    "badge-sua_xong",
    "badge-da_gui_lai",
    "badge-tu_choi",
    "badge-cho_xu_ly",
    "badge-dang_xu_ly",
    "badge-hoan_tat",
    "msg",
    "msg-ok",
    "msg-err",
    "msg-empty",
    "timeline-done",
  ],
};
