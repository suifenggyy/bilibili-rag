"use client";

import { useEffect, useState } from "react";
import { knowledgePipelineApi, type KnowledgePipelineRun } from "@/lib/api";

const failureLabels: Record<string, string> = {
  body_fetch_failed: "上游未获取到有效正文，请先重新收录",
  weak_signal: "正文过短，且没有摘要或要点",
};

function runLabel(run: KnowledgePipelineRun | null) {
  if (!run) return "正在读取运行状态";
  if (run.status === "idle") return "尚未运行";
  if (run.status === "running") return run.total === null ? "正在扫描 Inbox" : "正在处理 Inbox";
  if (run.status === "failed") return "运行失败";
  if (run.total === 0) return "没有待处理的 Markdown";
  return run.failed > 0 ? "运行结束，有文件处理失败" : "运行完成";
}

export default function KnowledgePipelinePanel() {
  const [run, setRun] = useState<KnowledgePipelineRun | null>(null);
  const [error, setError] = useState("");
  const [startError, setStartError] = useState("");
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    let active = true;
    let timeout: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const latest = await knowledgePipelineApi.getRun();
        if (active) {
          setRun(latest);
          setError("");
        }
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : "无法读取流水线状态");
      } finally {
        if (active) timeout = setTimeout(refresh, 2000);
      }
    }
    void refresh();
    return () => {
      active = false;
      clearTimeout(timeout);
    };
  }, []);

  async function start() {
    setStarting(true);
    setStartError("");
    try {
      setRun(await knowledgePipelineApi.start());
    } catch (cause) {
      setStartError(cause instanceof Error ? cause.message : "无法启动流水线");
    } finally {
      setStarting(false);
    }
  }

  const processed = run ? run.completed + run.failed : 0;
  return (
    <section aria-labelledby="pipeline-title">
      <div className="collection-heading collection-heading-action">
        <div>
          <h1 id="pipeline-title">知识流水线</h1>
          <p>解析 Inbox 中的待处理 Markdown，生成 Obsidian 知识笔记和主题页。</p>
        </div>
        <button type="button" className="btn btn-primary" onClick={start} disabled={!run || starting || run.status === "running"}>
          {starting ? "正在启动…" : run?.status === "running" ? "运行中…" : "运行待处理"}
        </button>
      </div>
      <div className="collection-surface pipeline-result">
        {error && <p role="alert" className="pipeline-error">{error}</p>}
        {startError && <p role="alert" className="pipeline-error">{startError}</p>}
        <h2 aria-live="polite">{!run && error ? "无法连接流水线" : runLabel(run)}</h2>
        {run?.error && <p role="alert" className="pipeline-error">{run.error}</p>}
        {run && run.status !== "idle" && (
          <>
            <dl className="pipeline-counts">
              <div><dt>本次待处理</dt><dd>{run.total ?? "—"}</dd></div>
              <div><dt>成功</dt><dd>{run.completed}</dd></div>
              <div><dt>失败</dt><dd>{run.failed}</dd></div>
            </dl>
            {run.total !== null && run.total > 0 && (
              <progress aria-label={`已处理 ${processed} / ${run.total}`} max={run.total} value={processed} />
            )}
          </>
        )}
        {run && run.failures.length > 0 && (
          <div>
            <h3>失败文件</h3>
            <ul className="pipeline-failures">
              {run.failures.map(({ path, error: detail }) => (
                <li key={path}><strong>{path}</strong><span>{failureLabels[detail] ?? detail}</span></li>
              ))}
            </ul>
          </div>
        )}
        <p>原始 Markdown 会保留在 Inbox；运行不依赖此页面保持打开。</p>
      </div>
    </section>
  );
}
