import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  base: './', // GitHub Pages serves the site from a subfolder
  // public/ links to ../web, so the dev server can serve the tiles. They are
  // about 700 MB, so the deploy workflow copies them rather than every build.
  build: { copyPublicDir: false },
});
