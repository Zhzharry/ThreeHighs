const api=require("../../services/api")
const fields={chest:"胸围 cm",hip:"臀围 cm",thigh:"腿围 cm",arm:"臂围 cm",activity:"活动系数（含训练）",weekly:"每周训练目标次数",protein:"每日蛋白质目标 g"}
const tip=title=>wx.showToast({title,icon:"none"})
const today=()=>new Date(Date.now()+28800000).toISOString().slice(0,10)
const result=r=>{if(r.code!==0) throw new Error(r.message);return r.data}
Page({
  data:{target:10,targets:Array.from({length:30},(_,i)=>i+1),days:7,ranges:[7,30,90],fields:Object.keys(fields).map(key=>({key,label:fields[key]})),values:{}},
  onLoad(o){
    this.setData({date:o.date&&o.date<=today()?o.date:today()})
    this.off=api.onConsentLost(()=>{this.closed=true;this.setData({info:null,review:null,values:{},history:[]})})
    this.refresh()
  },
  onUnload(){this.closed=true;this.off?.()},
  repTarget(e){this.setData({target:Number(e.detail.value)+1});this.refresh()},
  period(e){this.setData({days:Number(e.currentTarget.dataset.days)});this.refresh()},
  async refresh(){
    const ticket=this.ticket={}
    const {date,days}=this.data
    try{
      const query="?date="+date+"&days="+days
      const [info,review]=await Promise.all(["/fitness/progress","/monitoring/review"].map(path=>api.request(path+query+(path==="/fitness/progress"?"&target_reps="+this.data.target:"")).then(result)))
      review.stats.forEach(s=>{s.series=s.trend.slice(-7).join(" → ")})
      if(this.closed||ticket!==this.ticket)return
      const list=info.body.details
      const history=list.map(r=>({...r,text:Object.keys(r.metrics).map(k=>fields[k]+" "+r.metrics[k]).join("  ·  ")}))
      this.setData({info,review,history,error:"",values:list.find(r=>r.date===date)?.metrics||{}})
    }catch(e){if(!this.closed && ticket===this.ticket)this.setData({error:e.message||"读取失败"})}
  },
  change(e){this.setData({["values."+e.currentTarget.dataset.key]:e.detail.value})},
  async save(){
    try{
      result(await api.request("/fitness/progress?date="+this.data.date,{method:"PUT",data:this.data.values}))
      tip("已保存");this.refresh()
    }catch(e){tip(e.message)}
  },
  photo(){
    wx.chooseMedia({count:1,mediaType:["image"],success:async r=>{
      try{result(await api.upload("/fitness/photo?date="+this.data.date,r.tempFiles[0].tempFilePath));this.refresh()}
      catch(e){tip(e.message)}
    }})
  },
  preview(e){
    wx.downloadFile({url:api.getRuntimeConfig().apiBaseUrl+"/fitness/photo?date="+e.currentTarget.dataset.date,
      header:{Authorization:"Bearer "+wx.getStorageSync("access_token")},fail:()=>tip("读取失败"),
      success:r=>{if(!this.closed&&r.statusCode===200)wx.previewImage({urls:[r.tempFilePath]})}})
  },
  remove(e){
    const date=e.currentTarget.dataset.date
    wx.showModal({title:"删除 "+date+" 的照片？",success:async r=>{
      if(r.confirm)try{result(await api.request("/fitness/photo?date="+date,{method:"DELETE"}));this.refresh()}catch(e){tip(e.message)}
    }})
  }
})