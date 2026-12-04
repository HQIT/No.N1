import { useId } from "react";
import { usePreferences } from "../lib/preferences";
import type { Theme, Language } from "../lib/preferences";

const themes: {value: Theme; zh: string; en: string}[] = [
  {value: "light", zh: "浅色", en: "Light"},
  {value: "dark", zh: "深色", en: "Dark"},
  {value: "auto", zh: "跟随系统", en: "System"},
];

function ThemeIcon({theme}: {theme: Theme}) {
  return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {theme === "light" ? <><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></> : theme === "dark" ? <path d="M20.5 13A8.5 8.5 0 0 1 11 3.5 8.5 8.5 0 1 0 20.5 13Z"/> : <><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/></>}
  </svg>;
}

export default function PreferencesControls() {
  const p = usePreferences();
  const themeId = useId();
  const zh = p.locale === "zh";
  return <div className="preferences-controls" role="group" aria-label={zh ? "显示与语言" : "Appearance and language"}>
    <div className="theme-preference">
      <span id={themeId} className="theme-title">{zh ? "主题" : "Theme"}</span>
      <div className="theme-segments" role="radiogroup" aria-labelledby={themeId}>
        {themes.map(option => <label key={option.value} className="theme-option">
          <input type="radio" name={themeId} value={option.value} checked={p.theme === option.value} onChange={() => p.setTheme(option.value)}/>
          <span><ThemeIcon theme={option.value}/>{zh ? option.zh : option.en}</span>
        </label>)}
      </div>
    </div>
    <label><span>{zh ? "语言" : "Language"}</span>
      <select aria-label={zh ? "语言" : "Language"} value={p.language} onChange={e => p.setLanguage(e.target.value as Language)}>
        <option value="auto">Auto</option><option value="zh">中文</option><option value="en">English</option>
      </select>
    </label>
  </div>;
}
