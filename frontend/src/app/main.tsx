import { createRoot } from 'react-dom/client';
import { App } from '@/app/App';
import { Preview } from '@/app/Preview';
import 'katex/dist/katex.min.css';
import 'streamdown/styles.css';
import '@/styles/style.css';
import '@/styles/workbench.css';
import '@/styles/classroom.css';
createRoot(document.getElementById('root')!).render(location.pathname === '/preview' ? <Preview /> : <App />);
