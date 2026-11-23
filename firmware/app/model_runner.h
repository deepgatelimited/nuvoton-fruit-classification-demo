/*
 * The one place where the demo loop meets the model.
 *
 * Two builds exist. CMakeLists.txt picks one:
 *   model_runner_lib.cpp    a model library: libmodel.a and model.h, as the DeepGate platform
 *                           delivers them. It calls the Ethos-U driver directly.
 *                           Chosen with -DMODEL_PACKAGE=<folder>.
 *   model_runner_tflm.cpp   the model inside TensorFlow Lite Micro. The default, and the only
 *                           way to run a model that keeps operators on the CPU.
 */
#ifndef MODEL_RUNNER_H
#define MODEL_RUNNER_H

#include <stdbool.h>
#include <stdint.h>

struct ModelInfo
{
    uint8_t *input;                 /* write the picture here before every MODEL_Run() */
    uint32_t inputBytes;
    int inputRank;                  /* number of entries used in inputDims */
    int inputDims[4];
    bool inputSigned;               /* true: the model takes each pixel value minus 128 */

    uint8_t *arena;                 /* working memory the NPU reads and writes */
    uint32_t arenaBytes;

    int classCount;
    const char *const *classNames;
};

/* Load the model and describe it. Returns NULL on success, else the reason as text. */
const char *MODEL_Start(ModelInfo *info);

/* Run the model on the picture in info->input. False when the inference failed. */
bool MODEL_Run(void);

/* The best class of the last run and its probability, 0 to 1. */
void MODEL_Best(int *classIndex, float *score);

#endif /* MODEL_RUNNER_H */
