"use client";

import { useState, useEffect } from "react";
import ClampedTitle from "./ClampedTitle";
import ConfirmationDialog from "./ConfirmationDialog";
import {
  type CollectionUpdate,
  ProcessingRecord,
  ProcessingContent,
  ProcessingStage,
  processingApi,
  collectionApi,
} from "@/lib/api";

// ==================== 常量 ====================

const PLATFORM_LABELS: Record<string, string> = {
  bilibili: "B站",
  youtube: "YouTube",
  xiaoyuzhou: "小宇宙",
  douyin: "抖音",
  instapaper: "Instapaper",
};

const STAGE_LABELS: Record<string, { label: string; color: string }> = {
  pending: { label: "待处理", color: "#9ca3af" },
  asr_done: { label: "已转写", color: "#3b82f6" },
  correction_done: { label: "已纠错", color: "#8b5cf6" },
  completed: { label: "已完成", color: "#10b981" },
  failed: { label: "失败", color: "#ef4444" },
};

// ==================== 子组件 ====================

function StageBadge({ stage, failedStage }: { stage: ProcessingStage; failedStage?: string | null }) {
  const info = STAGE_LABELS[stage] ?? { label: stage, color: "#9ca3af" };
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 4,
        padding: "2px 8px",
        borderRadius: 12,
        fontSize: 12,
        fontWeight: 500,
        background: info.color + "22",
        color: info.color,
        border: `1px solid ${info.color}44`,
      }}
    >
      <span
        style={{
          width: 6,
          height: 6,
          borderRadius: "50%",
          background: info.color,
          flexShrink: 0,
        }}
      />
      {info.label}
      {stage === "failed" && failedStage && (
        <span style={{ opacity: 0.7, fontSize: 11 }}>({failedStage})</span>
      )}
    </span>
  );
}

function StageProgress({ record }: { record: ProcessingRecord }) {
  const stages: Array<{ key: string; label: string }> = [
    { key: "asr", label: "转写" },
    { key: "correction", label: "纠错" },
    { key: "summary", label: "摘要" },
  ];

  const stageReached = (stageKey: string): boolean => {
    const order: Record<string, number> = {
      pending: 0,
      asr_done: 1,
      correction_done: 2,
      completed: 4,
      failed: -1,
    };
    const stageOrder: Record<string, number> = {
      asr: 1,
      correction: 2,
      summary: 3,
      index: 4,
    };
    if (record.stage === "failed") {
      const failedIdx = stageOrder[record.failed_stage ?? ""] ?? 0;
      return stageOrder[stageKey] < failedIdx;
    }
    return order[record.stage] >= stageOrder[stageKey];
  };

  const isCurrent = (stageKey: string): boolean => {
    const map: Record<string, string> = {
      asr: "asr_done",
      correction: "correction_done",
    };
    return map[stageKey] === record.stage;
  };

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 2, fontSize: 11 }}>
      {stages.map((s, i) => {
        const done = stageReached(s.key);
        const current = isCurrent(s.key);
        const failed = record.stage === "failed" && record.failed_stage === s.key;
        return (
          <div key={s.key} style={{ display: "flex", alignItems: "center" }}>
            {i > 0 && (
              <div
                style={{
                  width: 12,
                  height: 1,
                  background: done ? "#10b981" : "#e5e7eb",
                  margin: "0 1px",
                }}
              />
            )}
            <span
              title={s.label}
              style={{
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                width: 22,
                height: 22,
                borderRadius: "50%",
                fontSize: 10,
                fontWeight: 600,
                background: failed
                  ? "#ef444422"
                  : current
                  ? "#3b82f622"
                  : done
                  ? "#10b98122"
                  : "#f3f4f6",
                color: failed ? "#ef4444" : current ? "#3b82f6" : done ? "#10b981" : "#9ca3af",
                border: `1.5px solid ${
                  failed ? "#ef444444" : current ? "#3b82f644" : done ? "#10b98144" : "#e5e7eb"
                }`,
              }}
            >
              {failed ? "✕" : done || current ? "✓" : s.label[0]}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function ContentModal({
  record,
  onClose,
}: {
  record: ProcessingRecord;
  onClose: () => void;
}) {
  const [content, setContent] = useState<ProcessingContent | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    processingApi
      .getContent(record.platform, record.content_id)
      .then(setContent)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [record.platform, record.content_id]);

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0,0,0,0.45)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        zIndex: 1000,
      }}
      onClick={onClose}
    >
      <div
        style={{
          background: "#fff",
          borderRadius: 12,
          width: "min(800px, 92vw)",
          maxHeight: "80vh",
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          boxShadow: "0 20px 60px rgba(0,0,0,0.2)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div
          style={{
            padding: "16px 20px",
            borderBottom: "1px solid #f3f4f6",
            display: "flex",
            alignItems: "flex-start",
            gap: 12,
          }}
        >
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 600, fontSize: 15, marginBottom: 4, lineHeight: 1.4 }}>
              {content?.title ?? record.title ?? record.content_id}
            </div>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <span
                style={{
                  fontSize: 11,
                  padding: "1px 7px",
                  borderRadius: 10,
                  background: "#f3f4f6",
                  color: "#6b7280",
                }}
              >
                {PLATFORM_LABELS[record.platform] ?? record.platform}
              </span>
              <StageBadge stage={record.stage} failedStage={record.failed_stage} />
            </div>
          </div>
          <button
            onClick={onClose}
            style={{
              padding: "4px 8px",
              border: "none",
              background: "none",
              cursor: "pointer",
              color: "#9ca3af",
              fontSize: 18,
              lineHeight: 1,
            }}
          >
            ✕
          </button>
        </div>

        {/* Body */}
        <div style={{ flex: 1, overflowY: "auto", padding: "16px 20px" }}>
          {loading && (
            <div style={{ textAlign: "center", color: "#9ca3af", padding: "40px 0" }}>
              加载中…
            </div>
          )}
          {error && (
            <div style={{ color: "#ef4444", padding: "20px 0", fontSize: 13 }}>
              {error}
            </div>
          )}
          {content && !loading && (
            <>
              {content.summary_block && (
                <div
                  style={{
                    background: "#f0fdf4",
                    border: "1px solid #bbf7d0",
                    borderRadius: 8,
                    padding: "12px 16px",
                    marginBottom: 16,
                    fontSize: 13,
                    color: "#166534",
                    lineHeight: 1.6,
                    whiteSpace: "pre-wrap",
                  }}
                >
                  <div style={{ fontWeight: 600, marginBottom: 6, fontSize: 12, color: "#15803d" }}>
                    📋 摘要
                  </div>
                  {content.summary_block}
                </div>
              )}
              {content.content ? (
                <pre
                  style={{
                    fontFamily: "inherit",
                    fontSize: 13,
                    lineHeight: 1.7,
                    whiteSpace: "pre-wrap",
                    color: "#374151",
                    margin: 0,
                  }}
                >
                  {content.content}
                </pre>
              ) : (
                <div style={{ color: "#9ca3af", textAlign: "center", padding: "30px 0", fontSize: 13 }}>
                  暂无文本内容
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

// ==================== 主组件 ====================

export default function ProcessingStatusPanel({ biliSession, collectionSession }: {
  biliSession: string | null;
  collectionSession: string;
}) {
  const [records, setRecords] = useState<ProcessingRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState<{ platform: ProcessingRecord["platform"]; jobId: string } | null>(null);
  const [disconnected, setDisconnected] = useState(false);
  const [connection, setConnection] = useState(0);
  const [recordToDelete, setRecordToDelete] = useState<ProcessingRecord | null>(null);

  // Filters
  const [filterPlatform, setFilterPlatform] = useState<string>("");
  const [filterStage, setFilterStage] = useState<string>("");
  const [filterQ, setFilterQ] = useState<string>("");
  const [inputQ, setInputQ] = useState<string>("");
  const [refresh, setRefresh] = useState(0);

  // Content modal
  const [viewRecord, setViewRecord] = useState<ProcessingRecord | null>(null);

  const markLoading = () => {
    setLoading(true);
    setError(null);
  };

  useEffect(() => {
    let active = true;
    void processingApi.list({
        platform: filterPlatform || undefined,
        stage: filterStage || undefined,
        q: filterQ || undefined,
        limit: 200,
    }).then((resp) => {
      if (active) setRecords(resp.records);
    }).catch((e: unknown) => {
      if (active) setError(e instanceof Error ? e.message : "加载失败");
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [filterPlatform, filterStage, filterQ, refresh]);

  useEffect(() => {
    if (!retry) return;
    const stream = collectionApi.events(retry.platform, retry.jobId);
    const disconnect = () => {
      stream.close();
      setDisconnected(true);
    };
    stream.onmessage = ({ data }) => {
      try {
        const update: CollectionUpdate = JSON.parse(data);
        const terminal = update.status === "completed" || update.status === "failed";
        setNotice(update.message || (terminal ? "重试已结束" : "正在重试收录…"));
        if (terminal) {
          stream.close();
          setRetry(null);
          setRefresh((value) => value + 1);
        }
      } catch {
        disconnect();
      }
    };
    stream.onerror = disconnect;
    return () => stream.close();
  }, [retry, connection]);

  async function act(action: () => Promise<void>) {
    setBusy(true);
    setActionError("");
    setNotice("");
    try {
      await action();
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "操作失败，请重试。");
    } finally {
      setBusy(false);
    }
  }

  function deleteRecord(record: ProcessingRecord) {
    setRecordToDelete(null);
    void act(async () => {
      await collectionApi.deleteFailedRecord(record.platform, record.content_id);
      setNotice("失败记录及关联的本地 Markdown 已删除。");
      setRefresh((value) => value + 1);
    });
  }

  function retryRecord(record: ProcessingRecord) {
    void act(async () => {
      const sessionId = record.platform === "bilibili" ? biliSession ?? ""
        : record.platform === "douyin" ? localStorage.getItem("douyin_session_id") ?? ""
        : record.platform === "instapaper" ? localStorage.getItem("instapaper_session_id") ?? ""
        : collectionSession;
      const { job_id } = await collectionApi.retryFailedRecord(record.platform, record.content_id, sessionId);
      setRetry({ platform: record.platform, jobId: job_id });
      setDisconnected(false);
      setNotice("正在重试收录…");
    });
  }

  function reconnect() {
    if (!retry) return;
    void act(async () => {
      if (await collectionApi.jobAvailable(retry.platform, retry.jobId)) {
        setDisconnected(false);
        setConnection((value) => value + 1);
        setNotice("正在重新连接重试任务…");
      } else {
        setRetry(null);
        setDisconnected(false);
        setRefresh((value) => value + 1);
        setActionError("重试任务已不存在，已重新读取收录记录。");
      }
    });
  }

  const handleSearch = () => {
    if (filterQ === inputQ) return;
    markLoading();
    setFilterQ(inputQ);
  };

  const formatDate = (iso: string | null) => {
    if (!iso) return "—";
    const d = new Date(iso);
    return d.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  };

  // Summary counts
  const counts = records.reduce(
    (acc, r) => {
      acc[r.stage] = (acc[r.stage] ?? 0) + 1;
      return acc;
    },
    {} as Record<string, number>
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", overflow: "hidden" }}>
      {/* Toolbar */}
      <div
        style={{
          padding: "12px 16px",
          borderBottom: "1px solid #f3f4f6",
          display: "flex",
          flexWrap: "wrap",
          gap: 8,
          alignItems: "center",
          background: "#fafafa",
        }}
      >
        {/* Search */}
        <div style={{ display: "flex", gap: 4, flex: "1 1 200px", minWidth: 0 }}>
          <input
            type="text"
            placeholder="搜索标题…"
            value={inputQ}
            onChange={(e) => setInputQ(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSearch()}
            style={{
              flex: 1,
              padding: "5px 10px",
              borderRadius: 6,
              border: "1px solid #e5e7eb",
              fontSize: 13,
              outline: "none",
            }}
          />
          <button
            onClick={handleSearch}
            style={{
              padding: "5px 12px",
              borderRadius: 6,
              background: "#3b82f6",
              color: "#fff",
              border: "none",
              fontSize: 13,
              cursor: "pointer",
            }}
          >
            搜索
          </button>
        </div>

        {/* Platform filter */}
        <select
          value={filterPlatform}
          onChange={(e) => { markLoading(); setFilterPlatform(e.target.value); }}
          style={{
            padding: "5px 10px",
            borderRadius: 6,
            border: "1px solid #e5e7eb",
            fontSize: 13,
            background: "#fff",
          }}
        >
          <option value="">全部来源</option>
          {Object.entries(PLATFORM_LABELS).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>

        {/* Stage filter */}
        <select
          value={filterStage}
          onChange={(e) => { markLoading(); setFilterStage(e.target.value); }}
          style={{
            padding: "5px 10px",
            borderRadius: 6,
            border: "1px solid #e5e7eb",
            fontSize: 13,
            background: "#fff",
          }}
        >
          <option value="">全部状态</option>
          {Object.entries(STAGE_LABELS).map(([v, { label }]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>

        {/* Refresh */}
        <button
          onClick={() => { markLoading(); setRefresh((value) => value + 1); }}
          disabled={loading}
          style={{
            padding: "5px 12px",
            borderRadius: 6,
            border: "1px solid #e5e7eb",
            background: "#fff",
            fontSize: 13,
            cursor: loading ? "not-allowed" : "pointer",
            color: "#374151",
          }}
        >
          {loading ? "加载中…" : "刷新"}
        </button>
        <button type="button" className="btn btn-outline" disabled={busy}
          onClick={() => void act(async () => { await collectionApi.openInbox(); })}>
          打开本地 Inbox
        </button>

        {/* Stats */}
        <div style={{ marginLeft: "auto", display: "flex", gap: 8, fontSize: 12, color: "#6b7280" }}>
          {Object.entries(STAGE_LABELS).map(([k, { label, color }]) =>
            counts[k] ? (
              <span key={k} style={{ color }}>
                {label}: {counts[k]}
              </span>
            ) : null
          )}
        </div>
      </div>

      {/* Table area */}
      <div style={{ flex: 1, overflow: "auto" }}>
        {actionError && <p className="pipeline-error" role="alert">{actionError}</p>}
        {notice && <p className="processing-notice" role="status">{notice}</p>}
        {disconnected && <p className="processing-notice" role="alert">
          重试状态连接中断。 <button type="button" className="btn btn-outline" disabled={busy} onClick={reconnect}>重新连接</button>
        </p>}
        {error && (
          <div style={{ padding: 20, color: "#ef4444", fontSize: 13 }}>{error}</div>
        )}
        {!loading && !error && records.length === 0 && (
          <div
            style={{
              padding: 40,
              textAlign: "center",
              color: "#9ca3af",
              fontSize: 14,
            }}
          >
            暂无处理记录{filterPlatform || filterStage || filterQ ? "（尝试清除筛选条件）" : ""}
          </div>
        )}
        {records.length > 0 && (
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr style={{ background: "#f9fafb", borderBottom: "1px solid #f3f4f6" }}>
                {["标题", "来源", "阶段进度", "状态", "更新时间", "操作"].map((h) => (
                  <th
                    key={h}
                    style={{
                      padding: "8px 12px",
                      textAlign: "left",
                      fontWeight: 600,
                      color: "#6b7280",
                      fontSize: 12,
                      whiteSpace: "nowrap",
                      position: "sticky",
                      top: 0,
                      background: "#f9fafb",
                      zIndex: 1,
                    }}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {records.map((rec) => {
                const key = `${rec.platform}:${rec.content_id}`;
                const title = rec.title ?? rec.content_id;
                return (
                  <tr
                    key={key}
                    style={{ borderBottom: "1px solid #f9fafb" }}
                    onMouseEnter={(e) =>
                      (e.currentTarget.style.background = "#fafafa")
                    }
                    onMouseLeave={(e) =>
                      (e.currentTarget.style.background = "transparent")
                    }
                  >
                    {/* Title */}
                    <td
                      style={{
                        padding: "10px 12px",
                        maxWidth: 300,
                      }}
                    >
                      <ClampedTitle
                        text={title}
                        onClick={() => setViewRecord(rec)}
                        style={{
                          color: rec.has_corrected ? "#1d4ed8" : "#374151",
                          fontWeight: 500,
                          fontSize: 13,
                          textDecoration: rec.has_corrected ? "underline" : "none",
                        }}
                      />
                    </td>

                    {/* Platform */}
                    <td style={{ padding: "10px 12px", whiteSpace: "nowrap" }}>
                      <span
                        style={{
                          fontSize: 12,
                          padding: "2px 8px",
                          borderRadius: 10,
                          background: "#f3f4f6",
                          color: "#4b5563",
                        }}
                      >
                        {PLATFORM_LABELS[rec.platform] ?? rec.platform}
                      </span>
                    </td>

                    {/* Stage progress */}
                    <td style={{ padding: "10px 12px" }}>
                      <StageProgress record={rec} />
                    </td>

                    {/* Stage badge */}
                    <td style={{ padding: "10px 12px", whiteSpace: "nowrap" }}>
                      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                        <StageBadge stage={rec.stage} failedStage={rec.failed_stage} />
                        {rec.stage === "failed" && rec.error_message && (
                          <span
                            title={rec.error_message}
                            style={{
                              fontSize: 11,
                              color: "#ef4444",
                              maxWidth: 160,
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                              display: "block",
                            }}
                          >
                            {rec.error_message.slice(0, 60)}
                          </span>
                        )}
                      </div>
                    </td>

                    {/* Updated at */}
                    <td style={{ padding: "10px 12px", whiteSpace: "nowrap", color: "#9ca3af" }}>
                      {formatDate(rec.updated_at)}
                    </td>
                    <td style={{ padding: "10px 12px" }}>
                      <div className="processing-record-actions">
                        {rec.has_markdown && (
                          <button type="button" className="btn btn-outline" disabled={busy}
                            onClick={() => void act(async () => { await collectionApi.openRecordFolder(rec.platform, rec.content_id); })}>
                            打开文件夹
                          </button>
                        )}
                        {rec.stage === "failed" && (
                          <>
                            <button type="button" className="btn btn-outline" disabled={busy || !!retry} onClick={() => retryRecord(rec)}>重试</button>
                            <button type="button" className="btn btn-outline processing-delete" disabled={busy || !!retry} onClick={() => setRecordToDelete(rec)}>删除</button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {recordToDelete && (
        <ConfirmationDialog
          title="删除失败记录"
          message={`删除「${recordToDelete.title ?? recordToDelete.content_id}」的失败记录及其关联的本地 Markdown？此操作无法撤销。`}
          confirmLabel="确认删除"
          onCancel={() => setRecordToDelete(null)}
          onConfirm={() => deleteRecord(recordToDelete)}
        />
      )}
      {/* Content modal */}
      {viewRecord && (
        <ContentModal record={viewRecord} onClose={() => setViewRecord(null)} />
      )}
    </div>
  );
}
