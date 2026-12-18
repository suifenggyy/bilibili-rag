"use client";

import { useEffect, useState } from "react";
import { settingsApi, youtubeApi, type WorkspaceEnv, type WorkspaceEnvItem } from "@/lib/api";
import ConfirmationDialog from "./ConfirmationDialog";

const groups = ["语音转写", "模型", "Obsidian 与知识流水线", "收藏来源", "其他"];
const backends = [
  ["whisper", "本地 Whisper"],
  ["ollama", "Ollama"],
  ["dashscope", "DashScope"],
  ["auto", "自动"],
];

export default function WorkspaceSettingsPanel({ sessionId, biliLoggedIn }: { sessionId: string; biliLoggedIn: boolean }) {
  const [config, setConfig] = useState<WorkspaceEnv | null>(null);
  const [changes, setChanges] = useState<Record<string, string | null>>({});
  const [revealed, setRevealed] = useState<Record<string, string | null>>({});
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmReload, setConfirmReload] = useState(false);
  const [cookie, setCookie] = useState<string | null>(null);
  const [cookieVisible, setCookieVisible] = useState(false);
  const [cookieConfigured, setCookieConfigured] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;
    void settingsApi.getEnv().then((result) => {
      if (active) setConfig(result);
    }).catch((cause: Error) => {
      if (active) setError(cause.message);
    });
    void youtubeApi.getCookieStatus(sessionId).then((result) => {
      if (active) setCookieConfigured(result.has_cookie);
    }).catch((cause: Error) => {
      if (active) setError(cause.message);
    });
    return () => { active = false; };
  }, [sessionId]);

  function change(key: string, value: string | null) {
    setChanges((previous) => ({ ...previous, [key]: value }));
    setNotice("");
  }

  async function reveal(item: WorkspaceEnvItem) {
    if (item.key in revealed) {
      setRevealed((previous) => Object.fromEntries(Object.entries(previous).filter(([key]) => key !== item.key)));
      return;
    }
    setBusy(true);
    try {
      setError("");
      const { value } = await settingsApi.reveal(item.key);
      setRevealed((previous) => ({ ...previous, [item.key]: value }));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "无法读取原值");
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!config) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setConfig(await settingsApi.saveEnv(config.version, changes));
      setChanges({});
      setRevealed({});
      setNotice("已保存到 .env。新任务使用最新配置；标记为需重启的选项除外。");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  async function reload() {
    setConfirmReload(false);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setConfig(await settingsApi.getEnv());
      setChanges({});
      setRevealed({});
      setCookie(null);
      setCookieVisible(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "读取失败");
    } finally {
      setBusy(false);
    }
  }

  async function toggleCookie() {
    if (cookieVisible) {
      setCookieVisible(false);
      setCookie(null);
      return;
    }
    setBusy(true);
    try {
      setError("");
      const { value } = await settingsApi.revealYoutubeCookie(sessionId);
      setCookie(value);
      setCookieVisible(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "无法读取 YouTube Cookie");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="workspace-settings-title">
      <div className="collection-heading collection-heading-action">
        <div>
          <h1 id="workspace-settings-title">设置</h1>
          <p>直接读写服务端 .env。B 站、抖音、YouTube 和小宇宙共用转写配置。</p>
        </div>
        <div className="settings-actions">
          <button type="button" className="btn btn-outline" onClick={() => {
            if (Object.keys(changes).length) setConfirmReload(true);
            else void reload();
          }} disabled={busy}>重新读取</button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={busy || !Object.keys(changes).length}>保存到 .env</button>
        </div>
      </div>
      {error && <p role="alert" className="pipeline-error">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <div className="collection-surface workspace-settings">
        <label>筛选配置项 <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="如 ASR、COOKIE" /></label>
        {!config && !error && <p role="status">正在读取配置…</p>}
        {groups.map((group) => {
          const term = query.trim().toUpperCase();
          const items = (config?.items ?? []).filter((item) =>
            item.group === group && (item.key.includes(term) || item.description?.toUpperCase().includes(term)),
          );
          if (!items.length) return null;
          items.sort((a, b) => Number(b.key === "ASR_BACKEND") - Number(a.key === "ASR_BACKEND") || a.key.localeCompare(b.key));
          return (
            <details key={group} open={group === "语音转写" || !!query}>
              <summary>{group} <span>({items.length})</span></summary>
              {items.map((item) => {
                const changed = item.key in changes;
                const visible = item.key in revealed;
                const value = (changed ? changes[item.key] : item.sensitive ? revealed[item.key] : item.value) ?? "";
                return (
                  <div className="settings-field" key={item.key}>
                    <label htmlFor={`env-${item.key}`}>
                      <strong>{item.key}</strong>
                      <small>{item.overridden ? "由进程环境覆盖" : item.stored ? "来自 .env" : item.configured ? "后端默认值" : "未配置"}{item.restart_required ? " · 需重启" : ""}</small>
                    </label>
                    {item.key === "ASR_BACKEND" ? (
                      <select id={`env-${item.key}`} aria-describedby={`help-${item.key}`} value={value} disabled={busy} onChange={(event) => change(item.key, event.target.value)}>
                        <option value="" disabled>使用后端默认值</option>
                        {value && !backends.some(([key]) => key === value) && <option value={value}>{value}</option>}
                        {backends.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                      </select>
                    ) : item.sensitive && visible ? (
                      <textarea id={`env-${item.key}`} aria-describedby={`help-${item.key}`} rows={3} value={value} disabled={busy} onChange={(event) => change(item.key, event.target.value)} autoComplete="off" />
                    ) : (
                      <input id={`env-${item.key}`} aria-describedby={`help-${item.key}`} type={item.sensitive ? "password" : "text"} value={value} disabled={busy} onChange={(event) => change(item.key, event.target.value)} placeholder={item.sensitive && item.configured ? "已配置，可显示或替换" : "未配置"} autoComplete="off" />
                    )}
                    <div className="settings-actions">
                      {item.sensitive && <button type="button" className="btn btn-outline" disabled={busy} onClick={() => reveal(item)}>{visible ? "隐藏" : "显示原值"}</button>}
                      {(item.stored || changed) && <button type="button" className="btn btn-outline" disabled={busy || (changed && changes[item.key] === null)} onClick={() => change(item.key, null)}>从 .env 移除</button>}
                    </div>
                    <p className="settings-description" id={`help-${item.key}`}>{item.description || "此配置项暂无中文说明。"}</p>
                  </div>
                );
              })}
            </details>
          );
        })}
        <details>
          <summary>现有平台会话</summary>
          <p>B 站：{biliLoggedIn ? "已登录" : "未登录"}。仍通过扫码管理。</p>
          <p>YouTube Cookie：{cookieConfigured === null ? "状态未读取" : cookieConfigured ? "已配置" : "未配置"}。更换或清除请使用 YouTube 收录面板。</p>
          {cookieConfigured && <button type="button" className="btn btn-outline" disabled={busy} onClick={toggleCookie}>{cookieVisible ? "隐藏 Cookie" : "显示已有 Cookie"}</button>}
          {cookieVisible && <textarea aria-label="已有 YouTube Cookie" readOnly value={cookie ?? ""} rows={5} />}
          <p>小宇宙和 Instapaper 的会话仍由各自的收录面板管理，不复制到 .env。</p>
        </details>
      </div>
      {confirmReload && (
        <ConfirmationDialog
          title="重新读取配置"
          message="放弃未保存的编辑，重新读取 .env？"
          confirmLabel="放弃并重新读取"
          onCancel={() => setConfirmReload(false)}
          onConfirm={() => void reload()}
        />
      )}
    </section>
  );
}
