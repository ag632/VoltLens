// Settings for the website.
// On your own computer the backend is on port 8000. After hosting on Render, put your backend address below.
const DEV = location.port === '5500';
window.VOLTLENS_API = DEV ? 'http://localhost:8000' : location.origin;
window.GOOGLE_CLIENT_ID = '';