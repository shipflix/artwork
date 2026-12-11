/* Pure selection logic shared by the gallery and export checks. */
(function(root){
 const api={
 normalize(value){return String(value).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim()},
 matches(record,query){const words=api.normalize(query).split(/\s+/).filter(Boolean),text=api.normalize(record.title+' '+record.category);return words.every(word=>text.includes(word))},
 restore(catalog,raw){
  const fallback=()=>({selected:new Set(catalog.filter(r=>r.recommended).map(r=>r.id)),hideFolderTitles:true,restored:false});
  try{const state=JSON.parse(raw);if(state?.version!==1||!Array.isArray(state.selectedIds)||!state.selectedIds.every(id=>typeof id==='string')||typeof state.hideFolderTitles!=='boolean')return fallback();const known=new Set(catalog.map(r=>r.id));return {selected:new Set(state.selectedIds.filter(id=>known.has(id))),hideFolderTitles:state.hideFolderTitles,restored:true}}catch{return fallback()}
 },
 serialize(selected,hideFolderTitles){return JSON.stringify({version:1,selectedIds:[...selected],hideFolderTitles})},
 configuration(shelves,selected,{hideFolderTitles=true}={}){
  const result=[];
  for(const shelf of shelves){
   const group=shelf.source.group._0;
   const folders=group.contentSources.filter(folder=>selected.has(folder.id));
   if(folders.length)result.push({...shelf,sortOrder:result.length,source:{...shelf.source,group:{...shelf.source.group,_0:{...group,hideTitle:hideFolderTitles,contentSources:folders}}}});
  }
  return result;
 }};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
 else root.ShipflixSelection=api;
})(typeof globalThis!=='undefined'?globalThis:this);
