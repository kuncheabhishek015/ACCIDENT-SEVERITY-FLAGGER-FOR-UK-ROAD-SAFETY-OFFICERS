/* Centralized Backend API Base URL Configuration
 *
 * When deploying the backend to Hugging Face Spaces (Docker) or any cloud host,
 * set API_BASE_URL below (without a trailing slash) and redeploy Firebase Hosting:
 *   Example: API_BASE_URL: 'https://username-accident-severity-flagger.hf.space'
 *
 * Leave API_BASE_URL as '' to use same-origin when hosted on the Docker/HF container,
 * or http://127.0.0.1:5000 when hosted on Firebase without a remote backend URL set.
 */
window.APP_CONFIG = Object.assign(
  {
    API_BASE_URL: 'https://accident-severity-flagger-api.onrender.com'
  },
  window.APP_CONFIG || {}
);
