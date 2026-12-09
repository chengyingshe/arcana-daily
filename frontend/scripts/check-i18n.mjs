import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../src/main.jsx',import.meta.url),'utf8');
const {I18N_ROWS:rows}=await import('../src/dictionaries.mjs');
if(/[\u3400-\u9fff]/u.test(source))throw new Error('Hardcoded Chinese outside dictionary');
const keys=new Set();
for(const row of rows){
  if(row.length!==8)throw new Error(`i18n key ${row[0]||'<missing>'} has ${row.length-1} translations; expected 7`);
  if(!row[0]||keys.has(row[0]))throw new Error(`Missing or duplicate i18n key: ${row[0]}`);
  if(row.slice(1).some(value=>typeof value!=='string'||!value.trim()))throw new Error(`Empty translation for ${row[0]}`);
  keys.add(row[0]);
}
const expectedCopy={
  refundPolicy:['退款与取消政策','Refund & Cancellation Policy','返金・キャンセルポリシー','환불 및 취소 정책','Política de reembolso y cancelación','Politique de remboursement et d’annulation','Rückerstattungs- und Stornierungsrichtlinie'],
  oauthCallbackInvalid:['登录链接无效或已过期，请重新登录。','This sign-in link is invalid or has expired. Please sign in again.','ログインリンクが無効か、有効期限が切れています。もう一度ログインしてください。','로그인 링크가 유효하지 않거나 만료되었습니다. 다시 로그인해 주세요.','Este enlace de inicio de sesión no es válido o ha caducado. Vuelve a iniciar sesión.','Ce lien de connexion est invalide ou a expiré. Veuillez vous reconnecter.','Dieser Anmeldelink ist ungültig oder abgelaufen. Bitte melde dich erneut an.']
};
for(const [key,expected] of Object.entries(expectedCopy)){
  const row=rows.find(item=>item[0]===key);
  if(!row||JSON.stringify(row.slice(1))!==JSON.stringify(expected))throw new Error(`Unexpected localized copy for ${key}`);
}
if(!source.includes("query.has('oauth_error')?'oauthCallbackInvalid'")||!source.includes("'/login?oauth_error=1'"))throw new Error('OAuth callback failure must return to localized login');
console.log(`i18n check passed: ${keys.size} identical keys across 7 languages; localized refund and OAuth callback copy asserted`);
