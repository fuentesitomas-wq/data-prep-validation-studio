/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        noir: {
          base: "#121212",
          panel: "#1E1E1E",
          elevated: "#252525",
          border: "#2E2E2E",
        },
        cyber: {
          green: "#00FF94",
          emerald: "#10B981",
          amber: "#F59E0B",
          red: "#EF4444",
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "sans-serif"],
        mono: ["'JetBrains Mono'", "Consolas", "'Cascadia Code'", "monospace"],
      },
    },
  },
  plugins: [],
};

