/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        lavender: { 50: "#f8f5ff", 100: "#f1ebff", 200: "#e4d9fd", 300: "#d2bffa", 400: "#b99cf4", 500: "#9f7aea", 600: "#8a5fd8", 700: "#7447bd", 800: "#5e3a98", 900: "#4b2f78" },
        lilac: { 50: "#fbf8fd", 100: "#f5eefa", 200: "#ebdcf4", 300: "#dcc2ea" },
        blush: { 50: "#fff6f8", 100: "#ffe9ef", 200: "#ffd3df", 300: "#fdb3c7", 400: "#f98aa8", 500: "#ef5f86", 600: "#d93f6a", 700: "#b52d55" },
        cream: { 50: "#fffdf9", 100: "#fdf8f0", 200: "#f9efe0" },
        plum: { 300: "#a98aa6", 400: "#8b6a88", 500: "#6e4c6c", 600: "#5a3a58", 700: "#472c46", 800: "#361f35", 900: "#2a1729" },
        risk: { low: "#34d399", moderate: "#fbbf24", high: "#fb7185", critical: "#be123c" },
      },
      fontFamily: {
        brand: ['"Great Vibes"', "cursive"],
        display: ['"Playfair Display"', "Georgia", "serif"],
        sans: ['"Plus Jakarta Sans"', "system-ui", "sans-serif"],
      },
      boxShadow: {
        soft: "0 1px 2px rgba(74,44,90,.04), 0 8px 24px -8px rgba(110,76,140,.18)",
        glow: "0 10px 40px -10px rgba(159,122,234,.55)",
        sos: "0 12px 32px -6px rgba(217,63,106,.6)",
      },
      borderRadius: { "4xl": "2rem" },
      backgroundImage: {
        "aura-gradient": "linear-gradient(135deg, #f1ebff 0%, #ffe9ef 50%, #fdf8f0 100%)",
        "aura-deep": "linear-gradient(135deg, #8a5fd8 0%, #b99cf4 45%, #f98aa8 100%)",
      },
      keyframes: {
        pulsering: { "0%": { transform: "scale(.9)", opacity: ".7" }, "100%": { transform: "scale(1.6)", opacity: "0" } },
      },
      animation: { pulsering: "pulsering 1.8s cubic-bezier(.2,.6,.4,1) infinite" },
    },
  },
  plugins: [],
};
