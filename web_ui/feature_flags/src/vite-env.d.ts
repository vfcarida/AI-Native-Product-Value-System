interface ImportMetaEnv {
  readonly VITE_FLAG_API_URL?: string;
  readonly VITE_FLAG_WS_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
