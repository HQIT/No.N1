import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import {readFileSync} from 'node:fs';
const release = readFileSync(new URL('../applications/workforce-registry/pyproject.toml', import.meta.url), 'utf8').match(/^version\s*=\s*"([^"]+)"/m)?.[1];
if (!release) throw new Error('No.N+1 release version is missing');
const license = readFileSync(new URL('../LICENSE.zh-CN.md', import.meta.url), 'utf8');
export default defineConfig({define:{__NON1_VERSION__:JSON.stringify(release),__NON1_LICENSE__:JSON.stringify(license)},base:'/',plugins:[react()],server:{proxy:{'/api':{target:process.env.NON1_API_URL||'http://127.0.0.1:13593'}}}});
