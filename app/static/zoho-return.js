// Commit a same-site page before returning, preserving the Strict Pulse session cookie.
const zohoReturnState=new URLSearchParams(location.search).get('result')==='connected'?'connected':'review';
location.replace('/connections?zoho='+zohoReturnState);
