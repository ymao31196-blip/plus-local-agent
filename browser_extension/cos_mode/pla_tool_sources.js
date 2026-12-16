  // Display identities only. These never widen the mode engine's own connector
  // allowlist or grant a connector any execution/pairing authority.
  function plaDisplaySource(name, resource = null) {
    const id = appIdOf(resource);
    const byId = value => value === 'asdk_app_6ac9118036f4819196b7908f6809c9fc' ? 'pla' :
      value === 'asdk_app_6b0943e0a6b08191bbe28882de74e66a' ? 'cos' : null;
    const normalized = typeof name === 'string' ? name.replaceAll('_',' ') : '';
    const named = byId(name) || (['pla','pla-test','pla test','plus local agent','plus-local-agent','pla desktop'].includes(normalized.toLowerCase()) ? 'pla' :
      PLAIN_APPS.some(app => app.toLowerCase() === normalized.toLowerCase()) || LEGACY_APPS.includes(normalized) || SUFFIXED_APP.test(normalized) ? 'cos' : null);
    const identified = byId(id);
    return identified && named && identified !== named ? null : identified || named;
  }
  function plaDisplayPathSource(path) {
    if (typeof path !== 'string' || path[0] !== '/') return null;
    const name = path.split('/')[1];
    return plaDisplaySource(name, path);
  }
  function plaDisplayResultSource(result) {
    return result ? plaDisplaySource(result.app,result.resource) : null;
  }

