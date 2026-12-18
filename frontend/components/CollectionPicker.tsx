"use client";

import { useEffect, useRef, useState } from "react";
import ClampedTitle from "./ClampedTitle";
import {
  collectionApi, type CollectionCandidate, type CollectionItemStatus,
  type CollectionPlatform, type CollectionScope, type CollectionUpdate,
} from "@/lib/api";

const labels: Record<CollectionItemStatus, string> = {
  pending: "未收录", running: "收录中", completed: "已收录", failed: "失败",
};

interface Props {
  platform: CollectionPlatform;
  scope: CollectionScope;
  disabled?: boolean;
  revision: number;
  start: (ids: string[]) => Promise<string>;
  downloadUrl?: (jobId: string) => string;
  onBusyChange: (busy: boolean) => void;
}

export default function CollectionPicker({ platform, scope, disabled, revision, start, downloadUrl, onBusyChange }: Props) {
  const [listing, setListing] = useState<{ scope: string; items: CollectionCandidate[] } | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [count, setCount] = useState(10);
  const [loading, setLoading] = useState(false);
  const [refreshLog, setRefreshLog] = useState<{ scope: string; messages: string[] } | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState<{ id: string; scope: string } | null>(null);
  const [update, setUpdate] = useState<CollectionUpdate | null>(null);
  const [streamError, setStreamError] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [connection, setConnection] = useState(0);
  const log = useRef<HTMLDivElement>(null);

  const scopeKey = JSON.stringify([scope, revision]);
  const items = listing?.scope === scopeKey ? listing.items : [];
  const terminal = update?.status === "completed" || update?.status === "failed";
  const busy = starting || (!!job && !terminal);
  const visibleUpdate = job?.scope === scopeKey ? update : null;
  const statusOf = (item: CollectionCandidate) => visibleUpdate?.item_states[item.id] ?? item.status;
  const selectedIds = items.filter((item) => selected.has(item.id)).map((item) => item.id);

  useEffect(() => { onBusyChange(busy); }, [busy, onBusyChange]);

  useEffect(() => {
    if (!job) return;
    const stream = collectionApi.events(platform, job.id);
    stream.onmessage = ({ data }) => {
      try {
        const event: CollectionUpdate = JSON.parse(data);
        setUpdate(event);
        setStreamError(false);
        if (event.status === "completed" || event.status === "failed") {
          stream.close();
          setListing((previous) => previous?.scope === job.scope ? {
            ...previous,
            items: previous.items.map((item) => ({
              ...item,
              status: event.item_states[item.id] ?? item.status,
            })),
          } : previous);
        }
      } catch {
        stream.close();
        setStreamError(true);
      }
    };
    stream.onerror = () => {
      stream.close();
      setStreamError(true);
    };
    return () => stream.close();
  }, [platform, job, connection]);

  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [update?.logs]);

  async function refresh() {
    setLoading(true);
    setError("");
    setRefreshLog({ scope: scopeKey, messages: [] });
    try {
      const candidates = await collectionApi.candidates(platform, scope, (message) => {
        setRefreshLog((previous) => previous?.scope === scopeKey
          ? { ...previous, messages: [...previous.messages, message] }
          : previous);
      });
      setListing({ scope: scopeKey, items: candidates });
      setSelected(new Set());
      setJob(null);
      setUpdate(null);
      setStreamError(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "无法刷新收录列表");
    } finally {
      setLoading(false);
    }
  }

  async function submit() {
    setStarting(true);
    setError("");
    try {
      const id = await start(selectedIds);
      setUpdate(null);
      setStreamError(false);
      setJob({ id, scope: scopeKey });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "无法启动收录");
    } finally {
      setStarting(false);
    }
  }

  async function reconnect() {
    if (!job) return;
    setReconnecting(true);
    try {
      if (await collectionApi.jobAvailable(platform, job.id)) {
        setStreamError(false);
        setConnection((value) => value + 1);
      } else {
        setJob(null);
        setUpdate(null);
        setListing(null);
        setSelected(new Set());
        setStreamError(false);
        setError("收录任务已不存在，请刷新列表确认已收录的内容。");
      }
    } catch {
      setStreamError(true);
    } finally {
      setReconnecting(false);
    }
  }

  return (
    <section className="export-step collection-picker" aria-label="按条目收录">
      <div className="export-step-title">按条目收录</div>
      <div className="settings-actions">
        <button type="button" className="btn btn-outline" onClick={refresh} disabled={disabled || loading || busy}>
          {loading ? "正在获取…" : "刷新可收录内容"}
        </button>
        {items.length > 0 && (
          <>
            <label>前 <input type="number" min={1} max={items.length} value={count} aria-label="前 N 条数量"
              onChange={(event) => setCount(Math.max(1, Math.floor(Number(event.target.value))))}
              disabled={busy || loading || disabled} /> 条</label>
            <button type="button" className="btn btn-outline" disabled={busy || loading || disabled}
              onClick={() => setSelected(new Set(items.filter((item) => statusOf(item) !== "completed").slice(0, count).map((item) => item.id)))}>
              选择前 N 条未收录内容
            </button>
            <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || loading || disabled || !selectedIds.length}>
              {starting ? "正在启动…" : `收录所选（${selectedIds.length}）`}
            </button>
          </>
        )}
      </div>
      {error && <p role="alert" className="pipeline-error">{error}</p>}
      {refreshLog?.scope === scopeKey && (
        <div className="collection-picker-log" role="log" aria-label="刷新日志">
          {refreshLog.messages.map((message, index) => <div key={index}>{message}</div>)}
        </div>
      )}
      {listing?.scope === scopeKey && !items.length && !loading && <p>没有可收录的内容。</p>}
      {items.length > 0 && (
        <div className="collection-picker-list">
          <table>
            <thead><tr><th>选择</th><th>标题</th><th>收录状态</th></tr></thead>
            <tbody>{items.map((item) => (
              <tr key={item.id}>
                <td><input type="checkbox" aria-label={`选择 ${item.title}`} checked={selected.has(item.id)}
                  disabled={busy || loading || disabled} onChange={(event) => {
                    const checked = event.target.checked;
                    setSelected((previous) => {
                      const next = new Set(previous);
                      if (checked) next.add(item.id); else next.delete(item.id);
                      return next;
                    });
                  }} /></td>
                <td><ClampedTitle text={item.title} /></td>
                <td>{labels[statusOf(item)]}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {job && (
        <div>
          <p role="status">{update?.message || (terminal ? "收录已结束" : "等待收录日志…")} {update && `${update.progress}%`}</p>
          {streamError && <p role="alert">日志连接中断。 <button type="button" className="btn btn-outline"
            disabled={reconnecting} onClick={reconnect}>{reconnecting ? "正在重连…" : "重连日志"}</button></p>}
          <div className="collection-picker-log" ref={log} role="log" aria-label="实时收录日志">
            {update?.logs.join("\n")}
          </div>
          {downloadUrl && update?.status === "completed" && Object.values(update.item_states).includes("completed") &&
            <a className="btn btn-outline" href={downloadUrl(job.id)}>下载 Markdown ZIP</a>}
        </div>
      )}
    </section>
  );
}
