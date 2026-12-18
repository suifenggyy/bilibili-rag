"use client";

import { useState, useSyncExternalStore } from "react";
import DouyinExportPanel from "@/components/DouyinExportPanel";
import ExportPanel from "@/components/ExportPanel";
import InstapaperExportPanel from "@/components/InstapaperExportPanel";
import KnowledgePipelinePanel from "@/components/KnowledgePipelinePanel";
import LoginModal from "@/components/LoginModal";
import ProcessingStatusPanel from "@/components/ProcessingStatusPanel";
import XiaoyuzhouKnowledgePanel from "@/components/XiaoyuzhouKnowledgePanel";
import YoutubeKnowledgePanel from "@/components/YoutubeKnowledgePanel";
import WorkspaceSettingsPanel from "@/components/WorkspaceSettingsPanel";
import { authApi, type UserInfo } from "@/lib/api";

const sources = [
  { id: "bilibili", label: "B 站" },
  { id: "douyin", label: "抖音" },
  { id: "instapaper", label: "Instapaper" },
  { id: "youtube", label: "YouTube" },
  { id: "xiaoyuzhou", label: "小宇宙" },
  { id: "status", label: "收录记录" },
] as const;

const sessionEvent = "bilimind-session-change";
const collectionSessionKey = "bilimind_collection_session";
function subscribeToSession(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener(sessionEvent, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(sessionEvent, callback);
  };
}
const getSession = () => localStorage.getItem("bili_session");
const getUser = () => localStorage.getItem("bili_user");
const getServerSession = () => null;
const getCollectionSession = () => localStorage.getItem(collectionSessionKey) ?? getSession() ?? "anon";

function pinCollectionSession() {
  if (!localStorage.getItem(collectionSessionKey)) {
    localStorage.setItem(collectionSessionKey, getCollectionSession());
  }
}

export default function Home() {
  const session = useSyncExternalStore(subscribeToSession, getSession, getServerSession);
  const user = useSyncExternalStore(subscribeToSession, getUser, getServerSession);
  const [showLogin, setShowLogin] = useState(false);
  const [authError, setAuthError] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const [workspace, setWorkspace] = useState<"collection" | "pipeline" | "settings">("collection");
  const [source, setSource] = useState<typeof sources[number]["id"]>("bilibili");
  const [visited, setVisited] = useState<Set<typeof source>>(new Set(["bilibili"]));
  const collectionSession = useSyncExternalStore(subscribeToSession, getCollectionSession, getServerSession) ?? "anon";

  function chooseSource(id: typeof source) {
    if (id === "douyin" || id === "youtube" || id === "xiaoyuzhou") pinCollectionSession();
    setSource(id);
    setVisited((previous) => new Set(previous).add(id));
  }

  function onLogin(sid: string, info: UserInfo) {
    localStorage.setItem("bili_session", sid);
    localStorage.setItem("bili_user", info.uname);
    window.dispatchEvent(new Event(sessionEvent));
    setAuthError("");
    setShowLogin(false);
  }

  async function onLogout() {
    if (!session) return;
    setSigningOut(true);
    setAuthError("");
    try {
      await authApi.logout(session);
      pinCollectionSession();
      localStorage.removeItem("bili_session");
      localStorage.removeItem("bili_user");
      window.dispatchEvent(new Event(sessionEvent));
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "退出登录失败");
    } finally {
      setSigningOut(false);
    }
  }

  return (
    <div className="app-shell collection-shell">
      <header className="app-topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6">
              <path d="M4 6h16M4 12h16M4 18h10" />
            </svg>
          </div>
          <div>
            <div className="brand-title">BiliMind</div>
            <div className="brand-subtitle">收藏工作台</div>
          </div>
        </div>
        {session && (
          <div className="topbar-actions">
            <span className="user-chip">B 站 · {user ?? "已登录"}</span>
            <button type="button" className="btn btn-outline" onClick={onLogout} disabled={signingOut}>退出登录</button>
          </div>
        )}
      </header>

      <main className="collection-main">
        <nav className="collection-nav" aria-label="工作区">
          <button type="button" aria-pressed={workspace === "collection"} onClick={() => setWorkspace("collection")}>收藏收录</button>
          <button type="button" aria-pressed={workspace === "pipeline"} onClick={() => setWorkspace("pipeline")}>知识流水线</button>
          <button type="button" aria-pressed={workspace === "settings"} onClick={() => setWorkspace("settings")}>设置</button>
        </nav>
        {authError && <p className="pipeline-error" role="alert">{authError}</p>}

        <section hidden={workspace !== "collection"} aria-labelledby="collection-title">
          <div className="collection-heading">
            <h1 id="collection-title">收藏收录</h1>
            <p>从各平台导出 Markdown，存入 Obsidian Inbox。</p>
          </div>
          <nav className="collection-nav source-nav" aria-label="收录来源">
            {sources.map(({ id, label }) => (
              <button type="button" key={id} aria-pressed={source === id} onClick={() => chooseSource(id)}>{label}</button>
            ))}
          </nav>
          {source !== "instapaper" && source !== "status" && (
            <p className="collection-settings-note">
              此来源使用统一转写配置。 <button type="button" className="btn btn-outline" onClick={() => setWorkspace("settings")}>打开转写设置</button>
            </p>
          )}
          <div className="collection-surface">
            <div hidden={source !== "bilibili"}>
              {session ? <ExportPanel sessionId={session} /> : (
                <div className="collection-empty">
                  <h2>登录 B 站以读取收藏夹</h2>
                  <p>登录仅用于 B 站收录，不影响其他来源或知识流水线。</p>
                  <button type="button" className="btn btn-primary" onClick={() => setShowLogin(true)}>扫码登录 B 站</button>
                </div>
              )}
            </div>
            {visited.has("douyin") && <div hidden={source !== "douyin"}><DouyinExportPanel sessionId={collectionSession} active={workspace === "collection" && source === "douyin"} /></div>}
            {visited.has("instapaper") && <div hidden={source !== "instapaper"}><InstapaperExportPanel active={workspace === "collection" && source === "instapaper"} /></div>}
            {visited.has("youtube") && <div hidden={source !== "youtube"}><YoutubeKnowledgePanel sessionId={collectionSession} active={workspace === "collection" && source === "youtube"} /></div>}
            {visited.has("xiaoyuzhou") && <div hidden={source !== "xiaoyuzhou"}><XiaoyuzhouKnowledgePanel sessionId={collectionSession} /></div>}
            {visited.has("status") && <div hidden={source !== "status"}><ProcessingStatusPanel biliSession={session} collectionSession={collectionSession} /></div>}
          </div>
        </section>
        {workspace === "pipeline" && <KnowledgePipelinePanel />}
        {workspace === "settings" && <WorkspaceSettingsPanel key={collectionSession} sessionId={collectionSession} biliLoggedIn={!!session} />}
      </main>
      <LoginModal isOpen={showLogin} onClose={() => setShowLogin(false)} onSuccess={onLogin} />
    </div>
  );
}
