import { useCallback, useEffect, useRef, useState } from 'react';
import { apiGet, describeError, isAbort } from '../lib/api';

export interface Resource<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  /** Loading while a previous successful response is still on screen. */
  stale: boolean;
  reload: () => void;
}

interface InternalState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

/**
 * Fetch a JSON endpoint whenever `url` changes.
 *
 * In-flight requests are aborted and out-of-order responses are discarded via a
 * monotonic request id, so a slow earlier filter can never overwrite a newer one.
 * A refetch keeps the previous render on screen (`stale`) instead of blanking the
 * layout; a failure clears the data so stale numbers are never shown beside an error.
 * `url === null` means "no request is valid right now" (e.g. an invalid date range).
 */
export function useApiResource<T>(url: string | null): Resource<T> {
  const [state, setState] = useState<InternalState<T>>({
    data: null,
    loading: url !== null,
    error: null,
  });
  const [nonce, setNonce] = useState(0);
  const latestRequest = useRef(0);

  useEffect(() => {
    if (url === null) {
      latestRequest.current += 1;
      setState({ data: null, loading: false, error: null });
      return;
    }

    const requestId = latestRequest.current + 1;
    latestRequest.current = requestId;
    const controller = new AbortController();

    setState((previous) => ({ data: previous.data, loading: true, error: null }));

    apiGet<T>(url, controller.signal)
      .then((data) => {
        if (latestRequest.current !== requestId) return;
        setState({ data, loading: false, error: null });
      })
      .catch((error: unknown) => {
        if (isAbort(error) || latestRequest.current !== requestId) return;
        setState({ data: null, loading: false, error: describeError(error) });
      });

    return () => controller.abort();
  }, [url, nonce]);

  const reload = useCallback(() => setNonce((value) => value + 1), []);

  return {
    data: state.data,
    loading: state.loading,
    error: state.error,
    stale: state.loading && state.data !== null,
    reload,
  };
}
