// Payload-only framing. Routing and provenance remain in delivery metadata.
export const quoted = value => JSON.stringify(String(value)).replace(/[<>&\p{Cf}\p{Zl}\p{Zp}]/gu,
  char => char.split('').map(unit => `\\u${unit.charCodeAt(0).toString(16).padStart(4, '0')}`).join(''));
export const collaboratorNotice = (_header, body, _kind = 'peer') => body;
export const codexPeerContent = ({ body }) => body;
