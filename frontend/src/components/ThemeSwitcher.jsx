import React from "react";
import { Terminal, FileSpreadsheet } from "lucide-react";

const THEME_OPTIONS = [
  {
    id: "dark",
    label: "Dark Noir",
    title: "Tema técnico oscuro (Dark Tech Noir)",
    Icon: Terminal,
  },
  {
    id: "excel",
    label: "Excel Light",
    title: "Tema corporativo claro (Corporate Excel Light)",
    Icon: FileSpreadsheet,
  },
];

export default function ThemeSwitcher({ theme, onChangeTheme }) {
  const isExcel = theme === "excel";

  return (
    <div
      role="group"
      aria-label="Selector de tema visual"
      className={`inline-flex items-center gap-1 rounded-md p-0.5 border shrink-0 transition-colors ${
        isExcel
          ? "bg-black/15 border-white/25"
          : "bg-[#121212] border-[#2E2E2E]"
      }`}
    >
      <span
        className={`hidden xl:inline px-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider select-none ${
          isExcel ? "text-white/85" : "text-zinc-500"
        }`}
      >
        Theme
      </span>

      {THEME_OPTIONS.map(({ id, label, title, Icon }) => {
        const active = theme === id;
        return (
          <button
            key={id}
            type="button"
            onClick={() => onChangeTheme(id)}
            aria-pressed={active}
            title={title}
            className={`inline-flex items-center gap-1 px-2 py-1 rounded font-mono text-[11px] font-semibold transition-all ${
              active
                ? isExcel
                  ? "bg-white text-[#107C41] shadow-sm"
                  : "bg-[#00FF94]/15 text-[#00FF94] border border-[#00FF94]/40"
                : isExcel
                ? "text-white/85 hover:text-white hover:bg-white/10 border border-transparent"
                : "text-zinc-400 hover:text-zinc-100 hover:bg-[#1E1E1E] border border-transparent"
            }`}
          >
            <Icon className="w-3 h-3 shrink-0" />
            <span className="hidden sm:inline">{label}</span>
          </button>
        );
      })}
    </div>
  );
}
