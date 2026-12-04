import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({base:'/',plugins:[react()],server:{proxy:{'/api':{target:process.env.NON1_API_URL||'http://127.0.0.1:13593'}}}});
