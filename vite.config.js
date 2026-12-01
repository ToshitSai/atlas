import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const buildCommit = process.env.VERCEL_GIT_COMMIT_SHA || process.env.GIT_COMMIT_SHA || 'local';

export default defineConfig({
  define: {
    __ATLAS_BUILD_VERSION__: JSON.stringify({ commit: buildCommit, builtAt: new Date().toISOString() })
  },
  plugins: [
    tailwindcss(),
    react()
  ],
  build: {
    rollupOptions: {
      output: {
        entryFileNames: 'assets/[name]-[hash].js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash].[ext]',
        manualChunks(id) {
          if (!id.includes('node_modules')) return;
          if (id.includes('/react/') || id.includes('/react-dom/') || id.includes('/scheduler/')) return 'react-vendor';
          if (id.includes('/recharts/') || id.includes('/d3-')) return 'charts-vendor';
          if (id.includes('/react-markdown/') || id.includes('/remark-') || id.includes('/unified/')) return 'markdown-vendor';
          if (id.includes('/highlight.js/')) return 'highlight-vendor';
        }
      }
    }
  },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      }
    },
    watch: {
      ignored: [
        '**/backend/**',
        '**/database/**',
        '**/agents/**',
        '**/sandbox/**',
        '**/datasets/**',
        '**/uploaded_datasets/**',
        '**/__pycache__/**',
        '**/*.py',
        '**/*.pyc',
        '**/*.parquet',
        '**/*.csv'
      ]
    }
  }
});
