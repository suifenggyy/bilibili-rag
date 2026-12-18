"use client";

import { useState, useEffect, useRef } from "react";
import CollectionPicker from "@/components/CollectionPicker";
import {
  FavoriteFolder,
  ExportRequest,
  ExportJobStatus,
  favoritesApi,
  exportApi,
  API_BASE_URL,
} from "@/lib/api";

interface Props {
  sessionId: string;
}

export default function ExportPanel({ sessionId }: Props) {
  const [folders, setFolders] = useState<FavoriteFolder[]>([]);
  const [loadingFolders, setLoadingFolders] = useState(true);
  const [selectedFolders, setSelectedFolders] = useState<Set<number>>(new Set());

  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<ExportJobStatus | null>(null);
  const [starting, setStarting] = useState(false);
  const [pickerBusy, setPickerBusy] = useState(false);
  const [pickerRevision, setPickerRevision] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const logRef = useRef<HTMLDivElement | null>(null);

  // 日志自动滚动
  useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [jobStatus?.logs?.length]);

  // 加载收藏夹列表
  useEffect(() => {
    setLoadingFolders(true);
    favoritesApi
      .getList(sessionId)
      .then((data) => {
        setFolders(data);
        // 默认全选
        setSelectedFolders(new Set(data.map((f) => f.media_id)));
      })
      .catch(() => setError("获取收藏夹失败，请刷新重试"))
      .finally(() => setLoadingFolders(false));
  }, [sessionId]);

  // 轮询任务状态
  useEffect(() => {
    if (!jobId) return;

    const poll = async () => {
      try {
        const status = await exportApi.getStatus(jobId);
        setJobStatus(status);
        if (status.status === "completed" || status.status === "failed") {
          if (pollRef.current) clearInterval(pollRef.current);
        }
      } catch {
        if (pollRef.current) clearInterval(pollRef.current);
      }
    };

    poll();
    pollRef.current = setInterval(poll, 2000);
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [jobId]);

  const toggleFolder = (mediaId: number) => {
    setSelectedFolders((prev) => {
      const next = new Set(prev);
      next.has(mediaId) ? next.delete(mediaId) : next.add(mediaId);
      return next;
    });
  };

  const toggleAll = () => {
    if (selectedFolders.size === folders.length) {
      setSelectedFolders(new Set());
    } else {
      setSelectedFolders(new Set(folders.map((f) => f.media_id)));
    }
  };

  const handleStart = async () => {
    if (selectedFolders.size === 0) {
      setError("请至少选择一个收藏夹");
      return;
    }
    setError(null);
    setStarting(true);
    setJobStatus(null);
    setJobId(null);

    const req: ExportRequest = {
      folder_ids: Array.from(selectedFolders),
    };

    try {
      const res = await exportApi.start(req, sessionId);
      setJobId(res.job_id);
      setPickerRevision((value) => value + 1);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "启动失败";
      setError(msg);
    } finally {
      setStarting(false);
    }
  };

  const handleDownload = () => {
    if (!jobId) return;
    const url = exportApi.getDownloadUrl(jobId);
    const a = document.createElement("a");
    a.href = url;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  const handleReset = () => {
    setJobId(null);
    setJobStatus(null);
    setError(null);
    if (pollRef.current) clearInterval(pollRef.current);
  };

  const isRunning =
    jobStatus?.status === "pending" || jobStatus?.status === "running";
  const isDone = jobStatus?.status === "completed";
  const isFailed = jobStatus?.status === "failed";

  return (
    <div className="export-panel">
      <div className="export-header">
        <h2 className="export-title">
          <svg width="18" height="18" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8" style={{ display: "inline", marginRight: 6, verticalAlign: "middle" }}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2M7 10l5 5m0 0l5-5m-5 5V4" />
          </svg>
          导出为 Markdown
        </h2>
        <p className="export-desc">
          将收藏夹视频转写内容批量导出为 Markdown，存入 Obsidian Inbox。
        </p>
      </div>

      {/* 步骤区域 */}
      <div className="export-body">

        {/* Step 1: 选择收藏夹 */}
        <section className="export-step">
          <div className="export-step-title">
            <span className="step-badge">1</span> 选择收藏夹
          </div>

          {loadingFolders ? (
            <p className="export-hint">加载中...</p>
          ) : folders.length === 0 ? (
            <p className="export-hint">暂无收藏夹</p>
          ) : (
            <div className="folder-list">
              <label className="folder-item folder-item-all" onClick={toggleAll}>
                <input
                  type="checkbox"
                  readOnly
                  checked={selectedFolders.size === folders.length}
                  className="folder-checkbox"
                />
                <span className="folder-name">全选（{folders.length} 个收藏夹）</span>
              </label>
              {folders.map((f) => (
                <label key={f.media_id} className="folder-item" onClick={() => toggleFolder(f.media_id)}>
                  <input
                    type="checkbox"
                    readOnly
                    checked={selectedFolders.has(f.media_id)}
                    className="folder-checkbox"
                  />
                  <span className="folder-name">{f.title}</span>
                  <span className="folder-count">{f.media_count} 个视频</span>
                </label>
              ))}
            </div>
          )}
        </section>

        <CollectionPicker platform="bilibili" revision={pickerRevision} scope={{ session_id: sessionId, source_ids: Array.from(selectedFolders) }}
          disabled={!selectedFolders.size || starting || (!!jobId && !isDone && !isFailed)} onBusyChange={setPickerBusy}
          start={async (ids) => (await exportApi.start({ folder_ids: Array.from(selectedFolders), item_ids: ids }, sessionId)).job_id}
          downloadUrl={exportApi.getDownloadUrl} />

        <section className="export-step">
          <div className="export-step-title">
            <span className="step-badge">2</span> 批量导出
          </div>

          {error && (
            <div className="export-error">
              <svg width="16" height="16" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="12" /><line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
              {error}
            </div>
          )}

          {!jobStatus && !isRunning && (
            <button
              className="btn btn-primary btn-export"
              onClick={handleStart}
              disabled={pickerBusy || starting || selectedFolders.size === 0}
            >
              {starting ? "启动中..." : `导出 ${selectedFolders.size} 个收藏夹`}
            </button>
          )}

          {/* 进度区域 */}
          {jobStatus && (
            <div className="export-progress-wrap">
              {/* 状态徽章 */}
              <div className="export-status-row">
                <span className={`status-badge status-${jobStatus.status}`}>
                  {jobStatus.status === "pending" && "⏳ 等待中"}
                  {jobStatus.status === "running" && "🔄 转写中"}
                  {jobStatus.status === "completed" && "✅ 完成"}
                  {jobStatus.status === "failed" && "❌ 失败"}
                </span>
                <span className="export-msg">{jobStatus.message}</span>
              </div>

              {/* 进度条 */}
              {(isRunning || isDone) && (
                <div className="progress-bar-wrap">
                  <div
                    className="progress-bar-fill"
                    style={{ width: `${jobStatus.progress}%` }}
                  />
                </div>
              )}

              {/* 详情 */}
              {(isRunning || isDone) && (
                <div className="progress-detail">
                  <span>{jobStatus.processed_videos} / {jobStatus.total_videos} 个视频</span>
                  {jobStatus.file_count > 0 && (
                    <span>已生成 {jobStatus.file_count} 个文件</span>
                  )}
                </div>
              )}

              {isRunning && jobStatus.current_video && (
                <div className="progress-current">
                  <span className="current-label">当前：</span>
                  <span className="current-name">{jobStatus.current_video}</span>
                </div>
              )}

              {/* 日志区域 */}
              {jobStatus.logs && jobStatus.logs.length > 0 && (
                <div
                  ref={logRef}
                  className="export-log-box"
                  style={{
                    maxHeight: 200,
                    overflowY: "auto",
                    background: "var(--color-surface-alt, #1a1a2e)",
                    borderRadius: 6,
                    padding: "8px 10px",
                    fontSize: 12,
                    fontFamily: "monospace",
                    marginTop: 8,
                    color: "var(--color-text-secondary, #aaa)",
                  }}
                >
                  {jobStatus.logs.slice(-50).map((line, i) => (
                    <div key={i} style={{ lineHeight: 1.6 }}>{line}</div>
                  ))}
                </div>
              )}

              {/* 完成后操作 */}
              {isDone && (
                <div className="export-actions">
                  <button className="btn btn-primary" onClick={handleDownload}>
                    <svg width="16" height="16" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2" style={{ marginRight: 6 }}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2M7 10l5 5m0 0l5-5m-5 5V4" />
                    </svg>
                    下载 ZIP（{jobStatus.file_count} 个文件）
                  </button>
                  <button className="btn btn-outline" onClick={handleReset}>
                    重新导出
                  </button>
                </div>
              )}

              {isFailed && (
                <button className="btn btn-outline" onClick={handleReset}>
                  重试
                </button>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
