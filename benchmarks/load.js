import http from "k6/http";
import {check} from "k6";
export const options = {vus:5,duration:"20s",thresholds:{http_req_failed:["rate<0.01"]}};
export default function(){
 const headers={"Content-Type":"application/json"};
 if(__ENV.RIFT_API_KEY)headers.Authorization="Bearer "+__ENV.RIFT_API_KEY;
 const r=http.post((__ENV.RIFT_URL||"http://127.0.0.1:8000")+"/v1/demo/search",JSON.stringify({query:"Atlas",k:5}),{headers});
 check(r,{"search returned evidence":res=>res.status===200&&res.json("hits").length>0});
}
