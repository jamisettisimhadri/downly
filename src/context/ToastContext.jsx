import { createContext, useCallback, useContext, useMemo, useState } from 'react';
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react';

const ToastContext = createContext(null);

const ICONS = {
  success: CheckCircle2,
  error: AlertCircle,
  info: Info,
};

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);

  const dismiss = useCallback((id) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const push = useCallback(
    (type, title, message, action) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((current) => [...current, { id, type, title, message, action }]);
      setTimeout(() => dismiss(id), action ? 12000 : 4500);
    },
    [dismiss],
  );

  const value = useMemo(
    () => ({
      success: (title, message, action) => push('success', title, message, action),
      error: (title, message, action) => push('error', title, message, action),
      info: (title, message, action) => push('info', title, message, action),
      dismiss,
    }),
    [push, dismiss],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toast-stack" role="region" aria-label="Notifications">
        {toasts.map((toast) => {
          const Icon = ICONS[toast.type] || Info;
          return (
            <div className={`toast toast--${toast.type}`} key={toast.id} role="status">
              <span className="toast__icon">
                <Icon size={19} />
              </span>
              <div className="toast__body">
                <strong>{toast.title}</strong>
                {toast.message && <span>{toast.message}</span>}
                {toast.action?.href && (
                  <a className="toast__action" href={toast.action.href} download>
                    {toast.action.label || 'Save again'}
                  </a>
                )}
              </div>
              <button
                type="button"
                className="toast__close"
                onClick={() => dismiss(toast.id)}
                aria-label="Dismiss notification"
              >
                <X size={16} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) throw new Error('useToast must be used inside ToastProvider');
  return context;
}
