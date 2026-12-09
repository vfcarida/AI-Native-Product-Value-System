import React, { useCallback, useEffect, useState } from 'react';
import { useWebSocket } from './hooks/useWebSocket';
import { CreateFlag } from './pages/CreateFlag';
import { FlagDetails } from './pages/FlagDetails';
import { FlagList } from './pages/FlagList';
import {
  deriveWebSocketUrl,
  getApiBaseUrl,
  getStoredApiKey,
  setStoredApiKey,
} from './services/flagsApi';

type Route =
  | { kind: 'list' }
  | { kind: 'create' }
  | { kind: 'detail'; flagKey: string };

function parseRoute(pathname: string): Route {
  const clean = pathname.replace(/\/+$/, '') || '/flags';
  if (clean === '/' || clean === '/flags') {
    return { kind: 'list' };
  }
  if (clean === '/flags/new') {
    return { kind: 'create' };
  }
  const match = /^\/flags\/([^/]+)$/.exec(clean);
  if (match && match[1]) {
    return { kind: 'detail', flagKey: decodeURIComponent(match[1]) };
  }
  return { kind: 'list' };
}

export const App: React.FC = () => {
  const [pathname, setPathname] = useState<string>(() => window.location.pathname);
  const [apiKeyInput, setApiKeyInput] = useState<string>(() => getStoredApiKey());
  const [activeKey, setActiveKey] = useState<string>(() => getStoredApiKey());
  const [authVersion, setAuthVersion] = useState(0);

  useEffect(() => {
    const onPopState = (): void => setPathname(window.location.pathname);
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const navigate = useCallback((nextPath: string) => {
    if (window.location.pathname !== nextPath) {
      window.history.pushState(null, '', nextPath);
    }
    setPathname(nextPath);
  }, []);

  const wsUrl = deriveWebSocketUrl(activeKey);
  const { status: wsStatus, lastMessage } = useWebSocket(wsUrl, {
    enabled: Boolean(activeKey),
    reconnectDelayMs: 5000,
  });

  const handleApplyKey = (event: React.FormEvent): void => {
    event.preventDefault();
    setStoredApiKey(apiKeyInput);
    setActiveKey(apiKeyInput.trim());
    setAuthVersion((v) => v + 1);
  };

  const route = parseRoute(pathname);
  const wsBadgeClass =
    wsStatus === 'connected'
      ? 'ff-badge--ok'
      : wsStatus === 'connecting'
        ? 'ff-badge--warn'
        : 'ff-badge--off';

  return (
    <div>
      <header className="ff-header">
        <button type="button" className="ff-brand" onClick={() => navigate('/flags')}>
          <span>PVS Feature Flags</span>
          <span className={`ff-badge ${wsBadgeClass}`}>WS: {wsStatus}</span>
        </button>

        <form className="ff-row" onSubmit={handleApplyKey}>
          <input
            type="password"
            aria-label="Session API key"
            className="ff-input"
            placeholder={`API key for ${getApiBaseUrl()}`}
            value={apiKeyInput}
            onChange={(event) => setApiKeyInput(event.target.value)}
            autoComplete="off"
          />
          <button type="submit" className="ff-btn ff-btn--secondary">
            {activeKey ? 'Update key' : 'Connect'}
          </button>
        </form>
      </header>

      <main className="ff-container">
        {route.kind === 'create' && <CreateFlag onNavigate={navigate} />}
        {route.kind === 'detail' && (
          <FlagDetails
            flagKey={route.flagKey}
            lastMessage={lastMessage}
            authVersion={authVersion}
            onNavigate={navigate}
          />
        )}
        {route.kind === 'list' && (
          <FlagList lastMessage={lastMessage} authVersion={authVersion} onNavigate={navigate} />
        )}
      </main>
    </div>
  );
};

export default App;
