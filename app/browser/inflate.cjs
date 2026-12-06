// Public, integrity-pinned Chromium assets only. No credentials are passed here.
const fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib');
const {pipeline}=require('node:stream/promises');
const {Transform}=require('node:stream');
async function main(){
 const [source,target]=process.argv.slice(2);
 for(const name of ['chromium','al2023.tar','fonts.tar','swiftshader.tar']){
  let size=0;
  const bound=new Transform({transform(chunk,encoding,done){size+=chunk.length;done(size>600000000?Error('Asset limit'):null,chunk);}});
  await pipeline(fs.createReadStream(path.join(source,name+'.br')),zlib.createBrotliDecompress(),bound,fs.createWriteStream(path.join(target,name),{mode:0o700}));
 }
}
main().catch(()=>process.exit(1));
