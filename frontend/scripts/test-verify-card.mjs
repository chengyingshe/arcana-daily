import assert from 'node:assert/strict';
import {test} from 'node:test';
import {verifyCard} from '../src/verify-card.mjs';
test('generated day-card uses ledger image and no broken catalog link',()=>{
 const entry={card_slug:'day-card:01234567-89ab-cdef-0123-456789abcdef',payload:{image_path:'/assets/daycards/0123456789abcdef.png'}};
 assert.equal(verifyCard(entry).image_url,entry.payload.image_path);
 assert.equal(verifyCard(entry).href,null);
 for(const image_path of ['https://evil.invalid/x.png','/assets/daycards/../secret.png','//evil.invalid/a.png','javascript:alert(1)',undefined])assert.equal(verifyCard({...entry,payload:{image_path}}),null);
});
test('ordinary catalog image and link remain intact',()=>{
 const c={slug:'the-fool',name_en:'The Fool',image_url:'/assets/cards/the-fool.webp'};
 assert.deepEqual(verifyCard({card_slug:'the-fool'},[c]),{...c,href:'/cards/the-fool'});
 assert.equal(verifyCard({card_slug:'missing'}),null);
});
