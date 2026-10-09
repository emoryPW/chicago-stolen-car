import { useCallback, useEffect, useRef, useState } from 'react';
import { apiGet, describeError, isAbort } from '../lib/api';

export interface Resource<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  /** Loading while a previous successful response is still on screen. */
  stale: boolean;
  /** The request URL that produced `data`, or null when no response is held. */
  responseUrl: string | null;
  reload: () => void;
}

interface InternalState<T> {
  data: T | null;
  responseUrl: string | null;
  loading: boolean;
  error: string | null;
}

/**
 * Fetch a JSON endpoint whenever `url` changes.
 *
 * In-flight requests are aborted and out-of-order responses are discarded via a
 * monotonic request id, so a slow earlier filter can never overwrite a newer one.
 * A refetch keeps the previous render on screen (`stale`) with its `responseUrl`
 * instead of blanking the layout; a failure clears the data so stale numbers are
 * never shown beside an error.
 * `url === null` means "no request is valid right now" (e.g. an invalid date range).
 */
export function useApiResource<T>(url: string | null): Resource<T> {
  const [state, setState] = useState<InternalState<T>>({
    data: null,
    responseUrl: null,
    loading: url !== null,
    error: null,
  });
  const [nonce, setNonce] = useState(0);
  const latestRequest = useRef(0);

  useEffect(() => {
    if (url === null) {
      latestRequest.current += 1;
      setState({ data: null, responseUrl: null, loading: false, error: null });
      return;
    }

    const requestId = latestRequest.current + 1;
    latestRequest.current = requestId;
    const controller = new AbortController();

    setState((previous) => ({
      data: previous.data,
      responseUrl: previous.responseUrl,
      loading: true,
      error: null,
    }));

    apiGet<T>(url, controller.signal)
      .then((data) => {
        if (latestRequest.current !== requestId) return;
        setState({ data, responseUrl: url, loading: false, error: null });
      })
      .catch((error: unknown) => {
        if (isAbort(error) || latestRequest.current !== requestId) return;
        setState({ data: null, responseUrl: null, loading: false, error: describeError(error) });
      });

    return () => controller.abort();
  }, [url, nonce]);

  const reload = useCallback(() => setNonce((value) => value + 1), []);

  const isOutdatedUrl = url !== null && state.data !== null && state.responseUrl !== url;
  const loading = url !== null && (state.loading || isOutdatedUrl);
  const stale = loading && state.data !== null;

  return {
    data: url === null ? null : state.data,
    loading,
    error: url === null ? null : state.error,
    stale,
    responseUrl: url === null ? null : state.responseUrl,
    reload,
  };
}
