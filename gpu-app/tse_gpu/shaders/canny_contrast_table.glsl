#version 430
layout(local_size_x=1) in;
layout(std430,binding=0) buffer Histogram { uint bins[256]; uint remap[256]; };
uniform uint pixel_count;
// Exact floor(sum*255/count), without overflowing 32-bit products.
uint targetFor(uint sum) {
    uint hi,lo; umulExtended(sum,255u,hi,lo);
    uint a=0u,b=256u;
    for (int i=0;i<8;++i) {
        uint mid=(a+b)/2u,mhi,mlo; umulExtended(mid,pixel_count,mhi,mlo);
        if (mhi<hi || (mhi==hi && mlo<=lo)) a=mid; else b=mid;
    }
    return a;
}
void main() {
    uint sum=0u,j=0u;
    for (uint i=0u;i<256u;++i) {
        sum+=bins[i]; uint target=targetFor(sum);
        for (uint k=j+1u;k<=target;++k) remap[k]=i;
        j=target;
    }
}
