"use client";

import { useEffect, useId, useRef } from "react";

export default function ConfirmationDialog({ title, message, confirmLabel, onCancel, onConfirm }: {
  title: string;
  message: string;
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const messageId = useId();

  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
  }, []);

  return (
    <dialog ref={dialog} className="modal-card confirmation-dialog" aria-labelledby={titleId}
      aria-describedby={messageId} onClose={onCancel}>
      <h2 className="modal-title" id={titleId}>{title}</h2>
      <p className="modal-subtitle" id={messageId}>{message}</p>
      <div className="settings-actions">
        <button type="button" className="btn btn-outline" onClick={() => dialog.current?.close()}>取消</button>
        <button type="button" className="btn btn-primary" onClick={() => {
          dialog.current?.close();
          onConfirm();
        }}>{confirmLabel}</button>
      </div>
    </dialog>
  );
}
