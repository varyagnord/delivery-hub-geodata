// Streaming join for the fixed, attribute-only AS_* GAR XML snapshot export.
// Input order: ADDR_OBJ, HOUSES, HOUSES_PARAMS, ADM_HIERARCHY, MUN_HIERARCHY.
#include <algorithm>
#include <array>
#include <charconv>
#include <iostream>
#include <map>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>
#include <tuple>
using namespace std;
using Id=unsigned long long;
struct Name{int level;string label,type;Id parent=0,municipal=0;};
struct House{string number;Id parent=0,zip=0;};
unordered_map<Id,Name> names;
unordered_map<Id,House> houses;
string_view attr(string_view s,string_view field){
 auto i=s.find(field);if(i==s.npos)return {};
 s.remove_prefix(i+field.size());auto e=s.find('"');
 if(e==s.npos)throw runtime_error("Malformed attribute");
 return s.substr(0,e);
}
Id integer(string_view s){
 Id n=0;if(s.empty())return n;
 auto result=from_chars(s.data(),s.data()+s.size(),n);
 return result.ec==errc{}&&result.ptr==s.data()+s.size()?n:0;
}
string text(string_view s){
 if(s.size()>480||s.find_first_of("\r\n\t<>")!=s.npos)return {};
 return string(s);
}
void record(int kind,string_view row,string_view today){
 if(kind==2){
  if(row.find(" TYPEID=\"5\"")==row.npos||attr(row," ENDDATE=\"")<today||attr(row," STARTDATE=\"")>today)return;
 }else if(row.find(" ISACTIVE=\"1\"")==row.npos||(kind<2&&row.find(" ISACTUAL=\"1\"")==row.npos))return;
 auto id=integer(attr(row," OBJECTID=\""));if(!id)return;
 if(kind==0){
  auto label=text(attr(row," NAME=\"")),type=text(attr(row," TYPENAME=\""));
  if(!label.empty())names[id]={int(integer(attr(row," LEVEL=\""))),label,type};
 }else if(kind==1){
  auto n=text(attr(row," HOUSENUM=\""));if(n.empty()||n.size()>50)return;
  for(int i=1;i<=2;++i){
   auto v=text(attr(row,i==1?" ADDNUM1=\"":" ADDNUM2=\""));if(v.empty())continue;
   auto type=integer(attr(row,i==1?" ADDTYPE1=\"":" ADDTYPE2=\""));
   if(type<1||type>4)return;
   n+=(type==1?"к":type==2?"с":type==3?" соор. ":" лит. ")+v;
  }
  auto t=integer(attr(row," HOUSETYPE=\""));
  if(t==1)n="вл. "+n;
  else if(t==3)n="двлд. "+n;
  else if(t==5)n="зд. "+n;
  else if(t==7)n="стр. "+n;
  else if(t==8)n="соор. "+n;
  else if(t!=2)return;
  houses[id]={n};
 }else if(kind==2){
  auto v=integer(attr(row," VALUE=\""));auto h=houses.find(id);
  if(h!=houses.end()&&v>=100000&&v<=999999){
   auto &z=h->second.zip;z=z&&z!=v?1:v;
  }
 }else{
  auto p=integer(attr(row," PARENTOBJID=\""));if(!p)return;
  auto it=names.find(id);
  if(it!=names.end()){
   if(kind==3)it->second.parent=p;else it->second.municipal=p;
  }else if(auto h=houses.find(id);h!=houses.end()&&(kind==3||!h->second.parent))h->second.parent=p;
 }
}
bool city(const Name& n){
 return n.level==5||n.level==6||(n.level<=2&&(n.type=="г."||n.type=="г"));
}
Id ancestor(Id id,bool district,bool municipal){
 for(int i=0;i<15&&id;++i){
  auto it=names.find(id);if(it==names.end())break;
  const auto& n=it->second;
  if(district?(n.level>1&&n.level<=4):city(n))return id;
  id=municipal?n.municipal:n.parent;
 }
 return 0;
}
int main(int argc,char**argv){
 if(argc!=2)return 2;
 ios::sync_with_stdio(false);cin.tie(nullptr);
 string row;int kind=0;
 while(getline(cin,row,'>')){
  if(row.size()>65536)throw runtime_error("Bad GAR record");
  if(row=="\n#END"){kind++;continue;}
  if(kind>=5)return 3;
  record(kind,row,argv[1]);
 }
 if(kind!=5||names.size()<10||houses.size()<100){cerr<<kind<<" "<<names.size()<<" "<<houses.size()<<endl;return 4;}
 map<Id,vector<tuple<Id,string,Id>>> bystreet;
 for(const auto &[id,h]:houses){
  if(!h.parent||!names.count(h.parent))continue;
  bystreet[h.parent].emplace_back(h.zip>1?h.zip:0,h.number,id);
 }
 vector<Id> sorted;
 for(const auto& [id,n]:names)sorted.push_back(id);
 sort(sorted.begin(),sorted.end());
 for(auto id:sorted){
  auto &n=names.at(id);
  if(city(n)){
   auto district=ancestor(n.parent,true,false);
   if(!district)district=ancestor(n.municipal,true,true);
   cout<<"c\t"<<id<<"\t"<<n.label<<"\t"<<n.type<<"\t";
   if(district)cout<<names.at(district).label<<" "<<names.at(district).type;
   cout<<"\n";
  }
  if(n.level!=7&&n.level!=8&&!bystreet.count(id))continue;
  auto town=ancestor(id,false,false);
  if(!town)town=ancestor(id,false,true);
  if(!town)continue;
  cout<<"s\t"<<town<<"\t"<<id<<"\t"<<n.type<<" "<<n.label<<"\n";
  auto batch=bystreet.find(id);if(batch==bystreet.end())continue;
  auto &list=batch->second;
  sort(list.begin(),list.end());
  for(const auto &[zip,number,oid]:list)cout<<"h\t"<<id<<"\t"<<zip<<"\t"<<number<<"\t"<<oid<<"\n";
 }
 return cout.good()?0:5;
}
