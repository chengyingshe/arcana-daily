import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../src/main.jsx',import.meta.url),'utf8');
const match=source.match(/const I18N_ROWS=(\[.*?\]);\nconst LANGS=/s);
if(!match)throw new Error('Could not locate I18N_ROWS');
const rows=JSON.parse(match[1]);
const keys=new Set();
for(const row of rows){
  if(row.length!==8)throw new Error(`i18n key ${row[0]||'<missing>'} has ${row.length-1} translations; expected 7`);
  if(!row[0]||keys.has(row[0]))throw new Error(`Missing or duplicate i18n key: ${row[0]}`);
  if(row.slice(1).some(value=>typeof value!=='string'||!value.trim()))throw new Error(`Empty translation for ${row[0]}`);
  keys.add(row[0]);
}
console.log(`i18n check passed: ${keys.size} identical keys across 7 languages`);
