// Pure movement state, independent of rendering. Y is the player's feet.
export function createPlayer(spawn){return {x:spawn[0],y:spawn[1],z:spawn[2],vy:0,grounded:false,health:100};}
export function stepPlayer(p,input,dt,world){
 dt=Math.min(.025,Math.max(0,dt));if(p.health<=0)return;
 const speed=input.crouch?2:input.sprint?6.5:3.8;
 const length=Math.hypot(input.x,input.z)||1;
 const dx=input.x/length*speed*dt,dz=input.z/length*speed*dt;
 // Axis-separated movement allows sliding along walls instead of sticking.
 for(const axis of [0,1]){
  if((axis===0?dx:dz)===0)continue;
  const x=p.x+(axis===0?dx:0),z=p.z+(axis===1?dz:0);
  if(!world.blocked(p,x,z,input.crouch?1.1:1.75)){
   const floor=world.floor(x,z,p.y+.46,1);
   if(!Number.isFinite(floor)||floor<=p.y+.45){p.x=x;p.z=z;if(p.grounded&&Number.isFinite(floor)&&floor>=p.y-.25)p.y=floor;}
  }
 }
 if(input.jump&&p.grounded){p.vy=5;p.grounded=false;}
 p.vy-=18*dt;const next=p.y+p.vy*dt;
 const floor=world.floor(p.x,p.z,p.y+.46,Math.max(1,p.y-next+.5));
 if(p.vy<=0&&Number.isFinite(floor)&&next<=floor){
  if(p.vy< -10)p.health=Math.max(0,p.health-Math.round((-p.vy-10)*8));
  p.y=floor;p.vy=0;p.grounded=true;
 }else{p.y=next;p.grounded=false;}
 if(p.y< -1500)p.health=0;
}
