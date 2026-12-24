#version 430
layout(local_size_x=256) in;
layout(std430,binding=0) readonly buffer Input { uvec2 values[]; };
layout(std430,binding=1) buffer Output { uvec2 prefix[]; };
layout(std430,binding=2) buffer Totals { uvec2 totals[]; };
uniform uint count,group_origin;
uniform bool add_blocks;
shared uvec2 sums[256];
void main() {
    uint lane=gl_LocalInvocationID.x,block=group_origin+gl_WorkGroupID.x,i=block*256u+lane;
    if (add_blocks) { if (i<count) prefix[i]+=values[block]; return; }
    sums[lane]=i<count?values[i]:uvec2(0);barrier();
    for (uint step=1u;step<256u;step*=2u) {
        uvec2 add=lane>=step?sums[lane-step]:uvec2(0);barrier();
        sums[lane]+=add;barrier();
    }
    if (i<count) prefix[i]=lane==0u?uvec2(0):sums[lane-1u];
    if (lane==255u) totals[block]=sums[lane];
}
