// Multipart uploads expose progress through the browser's upload events.
export function uploadRequest(url, { method, body, headers, signal, onUpload }) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const abort = () => xhr.abort()
    const cleanup = () => signal?.removeEventListener('abort', abort)
    if (signal?.aborted) {
      reject(signal.reason)
      return
    }

    xhr.open(method, url)
    xhr.timeout = 120_000
    for (const [key, value] of headers) xhr.setRequestHeader(key, value)
    xhr.upload.onprogress = ({ loaded, total, lengthComputable }) => {
      onUpload({ phase: 'sending', progress: lengthComputable ? Math.min(100, Math.round(loaded / total * 100)) : null })
    }
    xhr.upload.onload = () => onUpload({ phase: 'starting', progress: 100 })
    xhr.onload = () => {
      cleanup()
      resolve(new Response(xhr.responseText, { status: xhr.status }))
    }
    xhr.onerror = () => {
      cleanup()
      reject(new Error('The connection dropped during upload. You can retry this submission.'))
    }
    xhr.ontimeout = () => {
      cleanup()
      reject(new Error('ForgeAI took too long to respond. You can retry this submission.'))
    }
    xhr.onabort = () => {
      cleanup()
      reject(signal?.reason ?? new DOMException('Upload aborted.', 'AbortError'))
    }

    signal?.addEventListener('abort', abort, { once: true })
    xhr.send(body)
  })
}
