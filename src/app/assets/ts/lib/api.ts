import axios, { AxiosInstance, InternalAxiosRequestConfig } from 'axios';

const API_BASE = '/api/v1';

/**
 * Centralized Axios instance for API requests.
 */
export const api: AxiosInstance = axios.create({
    baseURL: API_BASE,
    headers: {
        'Content-Type': 'application/json',
    },
});

// Add a request interceptor if needed
api.interceptors.request.use(
    (config: InternalAxiosRequestConfig) => {
        return config;
    },
    (error) => {
        return Promise.reject(error);
    }
);

let isRefreshing = false;

/** Los suscriptores solo esperan la señal de "refresh terminado". */
type RefreshSubscriber = () => void;

let refreshSubscribers: RefreshSubscriber[] = [];

function subscribeTokenRefresh(cb: RefreshSubscriber): void {
    refreshSubscribers.push(cb);
}

function onRefreshed(): void {
    // forEach (no map): los efectos secundarios no producen valor.
    refreshSubscribers.forEach(cb => cb());
    refreshSubscribers = [];
}

/** Request que ya fue reintentada tras un refresh de token. */
interface RetriableRequest extends InternalAxiosRequestConfig {
    _retry?: boolean;
}

// Add a response interceptor for global error handling and token refresh
api.interceptors.response.use(
    (response) => response,
    async (error) => {
        const originalRequest = error.config as RetriableRequest | undefined;

        // Catch 401 Unauthorized and ensure we haven't already retried
        if (error.response?.status === 401 && originalRequest && !originalRequest._retry) {

            // If another request is currently refreshing the token, just wait for it to finish
            if (isRefreshing) {
                return new Promise(resolve => {
                    subscribeTokenRefresh(() => {
                        resolve(api(originalRequest));
                    });
                });
            }

            originalRequest._retry = true;
            isRefreshing = true;

            try {
                // Call the refresh endpoint. HttpOnly cookies are automatically sent.
                await axios.post('/api/v1/auth/refresh', {}, { withCredentials: true });
                isRefreshing = false;
                onRefreshed();
                // Retry the original request
                return api(originalRequest);
            } catch (refreshError) {
                isRefreshing = false;
                // If the refresh token is expired/invalid, redirect to login
                window.location.href = '/sign/in/';
                return Promise.reject(refreshError);
            }
        }

        console.error('[API Error]', error.response?.data || error.message);
        return Promise.reject(error);
    }
);
