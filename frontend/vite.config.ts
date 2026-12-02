import { defineConfig, loadEnv } from 'vite';
export default defineConfig(({mode}) => ({server:{proxy:{'/api':{target:loadEnv(mode,'.','').BACKEND_URL || 'http://127.0.0.1:5000',changeOrigin:true}}}}));
