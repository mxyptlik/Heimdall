export const THEME_KEY = 'heimdall.theme';

/** Applies a saved light or dark choice before the first paint, so the page does not flash. */
export const THEME_INIT_SCRIPT = `try{var t=localStorage.getItem('${THEME_KEY}');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}catch(e){}`;
