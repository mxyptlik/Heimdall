// External DSH connector. Spike (T007) lives in src/spike/; production
// plugin lands in T037+. May import @heimdall/sdk and @heimdall/contracts
// plus supported public DSH packages. Must never import private agent-loop
// internals or server modules.
import { SDK_VERSION } from '@heimdall/sdk';

export const CONNECTOR_SDK_VERSION = SDK_VERSION;
export { installHeimdallPrepare } from './spike/heimdall-prepare.js';
export { payloadDigest, verifyBinding } from './spike/canonical-binding.js';
